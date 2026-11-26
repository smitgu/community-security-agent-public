// SPDX-License-Identifier: UNLICENSED
pragma solidity ^0.8.19;

import "@openzeppelin/contracts/access/Ownable.sol";
import "@openzeppelin/contracts/security/Pausable.sol";
import "@openzeppelin/contracts/token/ERC20/IERC20.sol";
import "@openzeppelin/contracts/token/ERC20/utils/SafeERC20.sol";
import "@openzeppelin/contracts/utils/cryptography/ECDSA.sol";
import "@openzeppelin/contracts/utils/cryptography/MerkleProof.sol";

/// @notice Merchants redeem USDC vouchers signed by Vantmoor's issuer key.
contract VoucherRedeemer is Ownable, Pausable {
    using SafeERC20 for IERC20;

    IERC20 public immutable usdc;
    address public issuer;
    bytes32 public merchantRoot; // allowlist of merchant payout addresses

    /// @dev replay protection: a signature can be used once
    mapping(bytes32 => bool) public redeemed;

    event Redeemed(bytes32 indexed key, address indexed merchant, uint256 amount);

    constructor(IERC20 _usdc, address _issuer, bytes32 _merchantRoot) {
        usdc = _usdc;
        issuer = _issuer;
        merchantRoot = _merchantRoot;
    }

    function redeem(uint256 amount, uint256 expiry, bytes calldata signature, bytes32[] calldata proof)
        external
        whenNotPaused
    {
        require(block.timestamp <= expiry, "expired");
        require(MerkleProof.verify(proof, merchantRoot, keccak256(abi.encodePacked(msg.sender))), "not a merchant");

        bytes32 key = keccak256(signature);
        require(!redeemed[key], "already redeemed");

        bytes32 digest = ECDSA.toEthSignedMessageHash(
            keccak256(abi.encode(address(this), block.chainid, msg.sender, amount, expiry))
        );
        require(ECDSA.recover(digest, signature) == issuer, "bad signature");

        redeemed[key] = true;
        usdc.safeTransfer(msg.sender, amount);
        emit Redeemed(key, msg.sender, amount);
    }

    function setIssuer(address a) external onlyOwner {
        issuer = a;
    }

    function setMerchantRoot(bytes32 r) external onlyOwner {
        merchantRoot = r;
    }

    function pause() external onlyOwner {
        _pause();
    }

    function unpause() external onlyOwner {
        _unpause();
    }
}
