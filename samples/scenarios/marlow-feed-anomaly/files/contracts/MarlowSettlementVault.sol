// SPDX-License-Identifier: UNLICENSED
pragma solidity 0.8.24;

interface IERC20 {
    function transfer(address to, uint256 amount) external returns (bool);
    function balanceOf(address account) external view returns (uint256);
}

/// @title MarlowSettlementVault
/// @notice Holds Marlow Remit's working USDC inventory on Ethereum and refills the payout
///         hot wallet. Deployed 2026-03-02 at 0x4d61726c6f5661756c7400000000000000000002.
/// @dev Roles:
///      owner    - Treasury multisig (2 of 3), 0x4d61726c6f536166650000000000000000000003
///      operator - treasury-rebalancer signer (AWS KMS), 0x4d61726c6f4f7073000000000000000000000004
///      guardian - security on-call hardware signer, 0x4d61726c6f477561726400000000000000000005
contract MarlowSettlementVault {
    IERC20 public immutable usdc;

    address public owner;
    address public operator;
    address public guardian;
    address public hotWallet;

    uint256 public dailyRefillLimit; // 3_000_000e6 at deployment
    uint256 public refilledToday;
    uint256 public dayStart;

    bool public paused;
    bool public frozen; // one-way, see freeze()

    uint256 public constant MIGRATION_DELAY = 72 hours;
    address public pendingMigration;
    uint256 public migrationReadyAt;

    event Refilled(address indexed hotWallet, uint256 amount, uint256 refilledToday);
    event Withdrawn(address indexed to, uint256 amount);
    event Paused(address indexed by);
    event Unpaused(address indexed by);
    event Frozen(address indexed by);
    event OperatorSet(address indexed operator);
    event HotWalletSet(address indexed hotWallet);
    event DailyRefillLimitSet(uint256 limit);
    event MigrationScheduled(address indexed to, uint256 readyAt);
    event Migrated(address indexed to, uint256 amount);

    error NotOwner();
    error NotOperator();
    error NotGuardian();
    error IsPaused();
    error IsFrozen();
    error NotFrozen();
    error OverDailyLimit();
    error MigrationNotReady();
    error TransferFailed();

    modifier onlyOwner() {
        if (msg.sender != owner) revert NotOwner();
        _;
    }

    modifier onlyOperator() {
        if (msg.sender != operator) revert NotOperator();
        _;
    }

    modifier onlyGuardian() {
        if (msg.sender != guardian) revert NotGuardian();
        _;
    }

    modifier notFrozen() {
        if (frozen) revert IsFrozen();
        _;
    }

    constructor(
        IERC20 usdc_,
        address owner_,
        address operator_,
        address guardian_,
        address hotWallet_,
        uint256 dailyRefillLimit_
    ) {
        usdc = usdc_;
        owner = owner_;
        operator = operator_;
        guardian = guardian_;
        hotWallet = hotWallet_;
        dailyRefillLimit = dailyRefillLimit_;
        dayStart = block.timestamp;
    }

    // ---------------------------------------------------------------- operator

    /// @notice Move USDC to the hot wallet, within the daily refill limit.
    function refillHot(uint256 amount) external onlyOperator notFrozen {
        if (paused) revert IsPaused();
        if (block.timestamp >= dayStart + 1 days) {
            dayStart = block.timestamp;
            refilledToday = 0;
        }
        if (refilledToday + amount > dailyRefillLimit) revert OverDailyLimit();
        refilledToday += amount;
        if (!usdc.transfer(hotWallet, amount)) revert TransferFailed();
        emit Refilled(hotWallet, amount, refilledToday);
    }

    // ---------------------------------------------------------------- owner

    /// @notice Send USDC to any address (OTC settlement, cold vault).
    function withdraw(address to, uint256 amount) external onlyOwner notFrozen {
        if (!usdc.transfer(to, amount)) revert TransferFailed();
        emit Withdrawn(to, amount);
    }

    function pause() external onlyOwner {
        paused = true;
        emit Paused(msg.sender);
    }

    function unpause() external onlyOwner notFrozen {
        paused = false;
        emit Unpaused(msg.sender);
    }

    function setOperator(address operator_) external onlyOwner notFrozen {
        operator = operator_;
        emit OperatorSet(operator_);
    }

    function setHotWallet(address hotWallet_) external onlyOwner notFrozen {
        hotWallet = hotWallet_;
        emit HotWalletSet(hotWallet_);
    }

    function setDailyRefillLimit(uint256 limit) external onlyOwner notFrozen {
        dailyRefillLimit = limit;
        emit DailyRefillLimitSet(limit);
    }

    // ---------------------------------------------------------------- emergency

    /// @notice Emergency stop for a compromised operator key or multisig signer.
    /// @dev One-way. There is no unfreeze. After a freeze every function above reverts,
    ///      including refills and owner withdrawals; the only way to move the USDC is
    ///      scheduleMigration() followed by executeMigration() after MIGRATION_DELAY.
    function freeze() external onlyGuardian {
        frozen = true;
        paused = true;
        emit Frozen(msg.sender);
    }

    function scheduleMigration(address to) external onlyOwner {
        if (!frozen) revert NotFrozen();
        pendingMigration = to;
        migrationReadyAt = block.timestamp + MIGRATION_DELAY;
        emit MigrationScheduled(to, migrationReadyAt);
    }

    function executeMigration() external onlyOwner {
        if (!frozen) revert NotFrozen();
        if (pendingMigration == address(0) || block.timestamp < migrationReadyAt) revert MigrationNotReady();
        uint256 amount = usdc.balanceOf(address(this));
        if (!usdc.transfer(pendingMigration, amount)) revert TransferFailed();
        emit Migrated(pendingMigration, amount);
    }
}
