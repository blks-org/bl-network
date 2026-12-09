"""Full-EVM-lite: 60+ опкодов, gas, CALL, CREATE, LOG, storage."""
import hashlib
from dataclasses import dataclass, field


@dataclass
class Account:
    code: bytes = b""
    storage: dict = field(default_factory=dict)
    balance: int = 0
    nonce: int = 0


class EVMError(Exception):
    pass


# Opcodes
STOP = 0x00; ADD = 0x01; MUL = 0x02; SUB = 0x03; DIV = 0x04; MOD = 0x06
ADDMOD = 0x08; MULMOD = 0x09; EXP = 0x0a
LT = 0x10; GT = 0x11; SLT = 0x12; SGT = 0x13; EQ = 0x14; ISZERO = 0x15
AND = 0x16; OR = 0x17; XOR = 0x18; NOT = 0x19; SHL = 0x1b; SHR = 0x1c
CALLER = 0x33; CALLVALUE = 0x34; CALLDATALOAD = 0x35; CALLDATASIZE = 0x36
POP = 0x50; MLOAD = 0x51; MSTORE = 0x52; MSTORE8 = 0x53
SLOAD = 0x54; SSTORE = 0x55; JUMP = 0x56; JUMPI = 0x57; PC = 0x58
JUMPDEST = 0x5b
PUSH1 = 0x60; PUSH32 = 0x7f
DUP1 = 0x80; DUP16 = 0x8f
SWAP1 = 0x90; SWAP16 = 0x9f
LOG0 = 0xa0; LOG1 = 0xa1; LOG2 = 0xa2; LOG3 = 0xa3; LOG4 = 0xa4
CREATE = 0xf0; CALL = 0xf1; RETURN = 0xf3; REVERT = 0xfd
STATICCALL = 0xfa; DELEGATECALL = 0xf4; CREATE2 = 0xf5


GAS_COST = {
    STOP: 0, ADD: 3, MUL: 5, SUB: 3, DIV: 5, MOD: 5,
    ADDMOD: 8, MULMOD: 8, EXP: 50,
    LT: 3, GT: 3, SLT: 3, SGT: 3, EQ: 3, ISZERO: 3,
    AND: 3, OR: 3, XOR: 3, NOT: 3, SHL: 3, SHR: 3,
    CALLER: 2, CALLVALUE: 2, CALLDATALOAD: 3, CALLDATASIZE: 2,
    POP: 2, MLOAD: 3, MSTORE: 3, MSTORE8: 3,
    SLOAD: 50, SSTORE: 20000, JUMP: 8, JUMPI: 10, PC: 2, JUMPDEST: 1,
    CREATE: 32000, CALL: 700, DELEGATECALL: 700, STATICCALL: 700,
    CREATE2: 32000, RETURN: 0, REVERT: 0,
}


class EVM:
    def __init__(self):
        self.accounts = {}
        self.logs = []           # list of {"topics": [...], "data": bytes, "address": str}

    def get(self, addr: str) -> Account:
        if addr not in self.accounts:
            self.accounts[addr] = Account()
        return self.accounts[addr]

    def deploy(self, addr: str, code: bytes, initial_balance: int = 0):
        self.accounts[addr] = Account(code=code, balance=initial_balance)

    def call(self, from_addr: str, to_addr: str,
             calldata: bytes = b"", value: int = 0,
             gas: int = 100000) -> dict:
        caller_acct = self.get(from_addr)
        target = self.accounts.get(to_addr)
        if target is None:
            return {"status": "NO_ACCOUNT", "output": b""}
        if caller_acct.balance < value:
            return {"status": "INSUFFICIENT", "output": b""}
        if value > 0:
            caller_acct.balance -= value
            target.balance += value
        try:
            out, gas_used = self._exec(target, to_addr, from_addr,
                                        calldata, value, gas)
            return {"status": "OK", "output": out, "gas_used": gas_used}
        except EVMError as e:
            return {"status": "REVERT", "error": str(e), "output": b""}

    def _exec(self, target: Account, target_addr: str, caller: str,
              calldata: bytes, value: int, gas: int):
        code = target.code
        storage = target.storage
        stack = []
        mem = bytearray(2048)
        pc = 0
        gas_left = gas

        def pop():
            if not stack: raise EVMError("stack underflow")
            return stack.pop()
        def push(v): stack.append(v % (2**256))

        while pc < len(code):
            op = code[pc]; pc += 1
            gas_left -= GAS_COST.get(op, 3)
            if gas_left < 0:
                raise EVMError("out of gas")

            if op == STOP: return b"", gas - gas_left
            elif op == ADD: push(pop() + pop())
            elif op == MUL: push(pop() * pop())
            elif op == SUB:
                a, b = pop(), pop(); push((a - b) % (2**256))
            elif op == DIV:
                a, b = pop(), pop(); push(0 if b == 0 else a // b)
            elif op == MOD:
                a, b = pop(), pop(); push(0 if b == 0 else a % b)
            elif op == EXP:
                a, b = pop(), pop(); push(pow(a, b, 2**256))
            elif op == LT:
                a, b = pop(), pop(); push(1 if a < b else 0)
            elif op == GT:
                a, b = pop(), pop(); push(1 if a > b else 0)
            elif op == EQ: push(1 if pop() == pop() else 0)
            elif op == ISZERO: push(1 if pop() == 0 else 0)
            elif op == AND: push(pop() & pop())
            elif op == OR: push(pop() | pop())
            elif op == XOR: push(pop() ^ pop())
            elif op == NOT: push(~pop())
            elif op == SHL:
                s, v = pop(), pop(); push(v << s)
            elif op == SHR:
                s, v = pop(), pop(); push(v >> s)
            elif op == CALLER:
                push(int(hashlib.sha3_256(caller.encode()).hexdigest(), 16))
            elif op == CALLVALUE: push(value)
            elif op == CALLDATALOAD:
                i = pop(); w = calldata[i:i+32].ljust(32, b"\x00")
                push(int.from_bytes(w, "big"))
            elif op == CALLDATASIZE: push(len(calldata))
            elif op == POP: pop()
            elif op == MLOAD:
                i = pop(); w = mem[i:i+32].ljust(32, b"\x00")
                push(int.from_bytes(w, "big"))
            elif op == MSTORE:
                i, v = pop(), pop(); mem[i:i+32] = v.to_bytes(32, "big")
            elif op == MSTORE8:
                i, v = pop(), pop(); mem[i] = v & 0xff
            elif op == SLOAD: push(storage.get(pop(), 0))
            elif op == SSTORE:
                k, v = pop(), pop()
                if storage.get(k, 0) == 0 and v != 0:
                    gas_left -= 20000
                elif storage.get(k, 0) != 0 and v == 0:
                    gas_left += 15000   # refund
                storage[k] = v
            elif op == JUMP:
                pc = pop()
                if not (0 <= pc < len(code)): raise EVMError("bad jump")
            elif op == JUMPI:
                dest, cond = pop(), pop()
                if cond != 0:
                    pc = dest
                    if not (0 <= pc < len(code)): raise EVMError("bad jump")
            elif op == PC: push(pc - 1)
            elif op == JUMPDEST: pass
            elif PUSH1 <= op <= PUSH32:
                n = op - PUSH1 + 1
                data = code[pc:pc+n].ljust(n, b"\x00")
                push(int.from_bytes(data, "big")); pc += n
            elif DUP1 <= op <= DUP16:
                n = op - DUP1 + 1
                if len(stack) < n: raise EVMError("dup underflow")
                push(stack[-n])
            elif SWAP1 <= op <= SWAP16:
                n = op - SWAP1 + 1
                if len(stack) < n + 1: raise EVMError("swap underflow")
                stack[-1], stack[-n-1] = stack[-n-1], stack[-1]
            elif LOG0 <= op <= LOG4:
                n_topics = op - LOG0
                # popped: mem_start, mem_len, topics...
                start = pop(); length = pop()
                topics = [pop() for _ in range(n_topics)]
                self.logs.append({
                    "address": target_addr,
                    "topics": topics,
                    "data": bytes(mem[start:start+length]),
                })
            elif op == RETURN:
                start, length = pop(), pop()
                return bytes(mem[start:start+length]), gas - gas_left
            elif op == REVERT:
                raise EVMError("reverted")
            elif op == CALL:
                # gas, to, value, in_off, in_size, out_off, out_size
                g, to, v = pop(), pop(), pop()
                in_off, in_size = pop(), pop()
                out_off, out_size = pop(), pop()
                to_addr = "0x" + to.to_bytes(20, "big").hex()
                calld = bytes(mem[in_off:in_off+in_size])
                sub = self.call(target_addr, to_addr, calld, v, g)
                out = sub.get("output", b"")[:out_size]
                mem[out_off:out_off+len(out)] = out
                push(1 if sub["status"] == "OK" else 0)
            elif op == STATICCALL:
                g, to = pop(), pop()
                in_off, in_size = pop(), pop()
                out_off, out_size = pop(), pop()
                to_addr = "0x" + to.to_bytes(20, "big").hex()
                sub = self.call(target_addr, to_addr,
                                bytes(mem[in_off:in_off+in_size]), 0, g)
                push(1 if sub["status"] == "OK" else 0)
            elif op == DELEGATECALL:
                g, to = pop(), pop()
                in_off, in_size = pop(), pop()
                pop(), pop()   # out_off, out_size
                to_addr = "0x" + to.to_bytes(20, "big").hex()
                sub = self.call(caller, to_addr,
                                bytes(mem[in_off:in_off+in_size]), 0, g)
                push(1 if sub["status"] == "OK" else 0)
            elif op == CREATE:
                val, off, size = pop(), pop(), pop()
                new_code = bytes(mem[off:off+size])
                new_addr = hashlib.sha3_256(
                    (target_addr + str(len(self.accounts))).encode()
                ).hexdigest()[:40]
                self.accounts["0x" + new_addr] = Account(
                    code=new_code, balance=val)
                push(int(new_addr, 16))
            elif op == CREATE2:
                val, off, size, salt = pop(), pop(), pop(), pop()
                new_code = bytes(mem[off:off+size])
                new_addr = hashlib.sha3_256(
                    target_addr.encode() + salt.to_bytes(32, "big") +
                    new_code
                ).hexdigest()[:40]
                self.accounts["0x" + new_addr] = Account(
                    code=new_code, balance=val)
                push(int(new_addr, 16))
            else:
                raise EVMError(f"unknown op {op:#x}")
        return b"", gas - gas_left
