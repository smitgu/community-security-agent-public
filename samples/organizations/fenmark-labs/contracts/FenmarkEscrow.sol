// SPDX-License-Identifier: UNLICENSED
// Fenmark Relay escrow, design draft (fictional sample). Not deployed.
pragma solidity 0.8.26;

import {IERC20} from "@openzeppelin/contracts/token/ERC20/IERC20.sol";
import {CCIPReceiver} from "@chainlink/contracts-ccip/src/v0.8/ccip/applications/CCIPReceiver.sol";
import {Client} from "@chainlink/contracts-ccip/src/v0.8/ccip/libraries/Client.sol";

contract FenmarkEscrow is CCIPReceiver {
    enum State { None, Open, Released, Refunded }
    struct Deposit { address sender; address recipient; uint256 amount; uint64 destChain; uint64 deadline; State state; }

    IERC20 public immutable usdc;
    address public destination;      // the registered destination contract (time-locked change, A2)
    uint256 public maxDeposit;
    mapping(bytes32 => Deposit) public deposits;

    constructor(address router, IERC20 _usdc, address _destination, uint256 _max) CCIPReceiver(router) {
        usdc = _usdc; destination = _destination; maxDeposit = _max;
    }

    function deposit(address recipient, uint256 amount, uint64 destChain, uint64 deadline) external returns (bytes32 id) {
        require(amount <= maxDeposit, "above maxDeposit");
        require(deadline >= block.timestamp + 2 hours, "deadline too soon");
        id = keccak256(abi.encode(msg.sender, recipient, amount, destChain, deadline, block.number));
        deposits[id] = Deposit(msg.sender, recipient, amount, destChain, deadline, State.Open);
        usdc.transferFrom(msg.sender, address(this), amount);
    }

    function _ccipReceive(Client.Any2EVMMessage memory m) internal override {
        require(abi.decode(m.sender, (address)) == destination, "unknown sender");
        (bytes32 id, address relayer) = abi.decode(m.data, (bytes32, address));
        Deposit storage d = deposits[id];
        require(d.state == State.Open, "not open");
        d.state = State.Released;
        usdc.transfer(relayer, d.amount);
    }

    function refund(bytes32 id) external {
        Deposit storage d = deposits[id];
        require(d.state == State.Open && block.timestamp > d.deadline, "not refundable");
        d.state = State.Refunded;
        usdc.transfer(d.sender, d.amount);
    }
}
