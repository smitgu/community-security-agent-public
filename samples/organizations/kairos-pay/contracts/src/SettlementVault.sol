// SPDX-License-Identifier: UNLICENSED
pragma solidity ^0.8.19;

import "@openzeppelin/contracts/access/Ownable.sol";
import "@openzeppelin/contracts/token/ERC20/utils/SafeERC20.sol";
import "@openzeppelin/contracts/security/ReentrancyGuard.sol";

interface IAggregatorV3 {
    function latestRoundData()
        external
        view
        returns (uint80 roundId, int256 answer, uint256 startedAt, uint256 updatedAt, uint80 answeredInRound);
}

interface ISwapRouter {
    struct ExactInputSingleParams {
        address tokenIn;
        address tokenOut;
        uint24 fee;
        address recipient;
        uint256 deadline;
        uint256 amountIn;
        uint256 amountOutMinimum;
        uint160 sqrtPriceLimitX96;
    }

    function exactInputSingle(ExactInputSingleParams calldata params) external payable returns (uint256 amountOut);
}

/// @dev Subset of the Across V3 SpokePool interface used for Ethereum -> Base rebalancing.
interface IAcrossSpokePool {
    function depositV3(
        address depositor,
        address recipient,
        address inputToken,
        address outputToken,
        uint256 inputAmount,
        uint256 outputAmount,
        uint256 destinationChainId,
        address exclusiveRelayer,
        uint32 quoteTimestamp,
        uint32 fillDeadline,
        uint32 exclusivityDeadline,
        bytes calldata message
    ) external payable;
}

/// @title SettlementVault
/// @notice Kairos Pay settlement float on Ethereum. Sweeps customer deposit forwarders, converts ETH
///         receipts to USDC and rebalances USDC to Base through Across.
/// @dev Owner is the Treasury Safe. The keeper is the Treasury Ops hot wallet (AWS KMS).
contract SettlementVault is Ownable, ReentrancyGuard {
    using SafeERC20 for IERC20;

    IERC20 public constant USDC = IERC20(0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48);
    IERC20 public constant USDT = IERC20(0xdAC17F958D2ee523a2206206994597C13D831ec7);
    address public constant WETH = 0xC02aaA39b223FE8D0A0e5C4F27eAD9083C756Cc2;
    address public constant BASE_USDC = 0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913;
    uint256 public constant BASE_CHAIN_ID = 8453;

    ISwapRouter public constant SWAP_ROUTER = ISwapRouter(0xE592427A0AEce92De3Edee1F18E0157C05861564);
    IAggregatorV3 public constant ETH_USD_FEED = IAggregatorV3(0x5f4eC3Df9cbd43714FE2740f5E3616155c5b8419);
    IAcrossSpokePool public constant SPOKE_POOL = IAcrossSpokePool(0x5c7BCd6E7De5423a257D81B442095A1a6ced35C5);

    uint24 public constant WETH_USDC_FEE_TIER = 500;
    uint256 public constant MAX_SLIPPAGE_BPS = 300;
    uint256 public constant MAX_BRIDGE_FEE_BPS = 50;

    address public keeper;
    address public baseRecipient;
    uint256 public slippageBps = 50;
    uint256 public bridgeFeeBps = 10;
    uint32 public fillWindow = 4 hours;

    event KeeperUpdated(address indexed previous, address indexed current);
    event BaseRecipientUpdated(address indexed previous, address indexed current);
    event ParamsUpdated(uint256 slippageBps, uint256 bridgeFeeBps, uint32 fillWindow);
    event EthReceived(address indexed from, uint256 amount);
    event Swept(address indexed token, uint256 addresses, uint256 total);
    event EthConverted(uint256 amountIn, uint256 amountOut, uint256 minOut);
    event BridgedToBase(uint256 inputAmount, uint256 outputAmount, address indexed recipient);
    event SentToTreasury(address indexed token, uint256 amount);
    event EmergencyWithdrawal(address indexed token, address indexed to, uint256 amount);

    modifier onlyKeeper() {
        require(msg.sender == keeper, "SV: not keeper");
        _;
    }

    constructor(address treasurySafe, address keeper_, address baseRecipient_) {
        require(treasurySafe != address(0) && baseRecipient_ != address(0), "SV: zero address");
        keeper = keeper_;
        baseRecipient = baseRecipient_;
        _transferOwnership(treasurySafe);
    }

    receive() external payable {
        emit EthReceived(msg.sender, msg.value);
    }

    // ---------------------------------------------------------------- keeper

    /// @notice Pulls the full balance of each deposit forwarder. Forwarders approve this vault on deployment.
    function sweep(IERC20 token, address[] calldata depositAddresses)
        external
        onlyKeeper
        nonReentrant
        returns (uint256 total)
    {
        require(address(token) == address(USDC) || address(token) == address(USDT), "SV: token");
        for (uint256 i = 0; i < depositAddresses.length; i++) {
            uint256 bal = token.balanceOf(depositAddresses[i]);
            if (bal == 0) continue;
            token.safeTransferFrom(depositAddresses[i], address(this), bal);
            total += bal;
        }
        emit Swept(address(token), depositAddresses.length, total);
    }

    function convertEthToUsdc(uint256 amountIn) external onlyKeeper nonReentrant returns (uint256 amountOut) {
        require(amountIn > 0 && amountIn <= address(this).balance, "SV: amount");
        uint256 minOut = _minUsdcOut(amountIn);
        amountOut = SWAP_ROUTER.exactInputSingle{value: amountIn}(
            ISwapRouter.ExactInputSingleParams({
                tokenIn: WETH,
                tokenOut: address(USDC),
                fee: WETH_USDC_FEE_TIER,
                recipient: address(this),
                deadline: block.timestamp,
                amountIn: amountIn,
                amountOutMinimum: minOut,
                sqrtPriceLimitX96: 0
            })
        );
        emit EthConverted(amountIn, amountOut, minOut);
    }

    function bridgeToBase(uint256 amount) external onlyKeeper nonReentrant {
        require(amount > 0 && amount <= USDC.balanceOf(address(this)), "SV: amount");
        uint256 outputAmount = (amount * (10_000 - bridgeFeeBps)) / 10_000;

        USDC.safeIncreaseAllowance(address(SPOKE_POOL), amount);
        SPOKE_POOL.depositV3(
            address(this),
            baseRecipient,
            address(USDC),
            BASE_USDC,
            amount,
            outputAmount,
            BASE_CHAIN_ID,
            address(0),
            uint32(block.timestamp),
            uint32(block.timestamp) + fillWindow,
            0,
            ""
        );
        emit BridgedToBase(amount, outputAmount, baseRecipient);
    }

    function sendToTreasury(IERC20 token, uint256 amount) external onlyKeeper nonReentrant {
        require(address(token) == address(USDC) || address(token) == address(USDT), "SV: token");
        token.safeTransfer(owner(), amount);
        emit SentToTreasury(address(token), amount);
    }

    // ----------------------------------------------------------------- views

    function quoteMinUsdcOut(uint256 amountIn) external view returns (uint256) {
        return _minUsdcOut(amountIn);
    }

    function _minUsdcOut(uint256 amountIn) internal view returns (uint256) {
        (, int256 answer,,,) = ETH_USD_FEED.latestRoundData();
        require(answer > 0, "SV: bad price");
        // ETH (18 dp) * ETH/USD (8 dp) -> USDC (6 dp)
        uint256 expectedOut = (amountIn * uint256(answer)) / 1e20;
        return (expectedOut * (10_000 - slippageBps)) / 10_000;
    }

    // ----------------------------------------------------------------- owner

    function setKeeper(address newKeeper) external onlyOwner {
        emit KeeperUpdated(keeper, newKeeper);
        keeper = newKeeper;
    }

    function setBaseRecipient(address newRecipient) external onlyOwner {
        require(newRecipient != address(0), "SV: zero address");
        emit BaseRecipientUpdated(baseRecipient, newRecipient);
        baseRecipient = newRecipient;
    }

    function setParams(uint256 slippageBps_, uint256 bridgeFeeBps_, uint32 fillWindow_) external onlyOwner {
        require(slippageBps_ <= MAX_SLIPPAGE_BPS, "SV: slippage");
        require(bridgeFeeBps_ <= MAX_BRIDGE_FEE_BPS, "SV: bridge fee");
        require(fillWindow_ >= 1 hours && fillWindow_ <= 6 hours, "SV: fill window");
        slippageBps = slippageBps_;
        bridgeFeeBps = bridgeFeeBps_;
        fillWindow = fillWindow_;
        emit ParamsUpdated(slippageBps_, bridgeFeeBps_, fillWindow_);
    }

    /// @notice token == address(0) withdraws ETH.
    function emergencyWithdraw(address token, address to, uint256 amount) external onlyOwner nonReentrant {
        require(to != address(0), "SV: zero address");
        if (token == address(0)) {
            (bool ok,) = to.call{value: amount}("");
            require(ok, "SV: eth transfer failed");
        } else {
            IERC20(token).safeTransfer(to, amount);
        }
        emit EmergencyWithdrawal(token, to, amount);
    }
}
