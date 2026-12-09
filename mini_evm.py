"""Mini-EVM: bytecode executor (~30 opcodes).

Not full EVM. Supports: arithmetic, comparison, storage, jumps, calls.
Stack-based, bytecode as bytes. Accounts with storage.
"""
import hashlib


# Opcodes
STOP = 0x00
ADD = 0x01
MUL = 0x02
SUB = 0x03
DIV = 0x04
MOD = 0x06
LT = 0x10
GT = 0x11
EQ = 0x14
ISZERO = 0x15
AND = 0x16
OR = 0x17
XOR = 0x18
NOT = 0x19
SHL = 0x1b
SHR = 0x1c
CALLER = 0x33
CALLVALUE = 0x34
CALLDATALOAD = 0x35
CALLDATASIZE = 0x36
POP = 0x50
MLOAD = 0x51
MSTORE = 0x52
SLOAD = 0x54
SSTORE = 0x55
JUMP = 0x56
JUMPI = 0x57
PC = 0x58
JUMPDEST = 0x5b
PUSH1 = 0x60
PUSH32 = 0x7f
DUP1 = 0x80
DUP16 = 0x8f
SWAP1 = 0x90
SWAP16 = 0x9f
RETURN = 0xf3
REVERT = 0xfd


class MiniEVM:
    def __init__(self):
        self.accounts = {}   # addr_hex -> {"balance": int, "storage": dict, "code": bytes}

    def deploy(self, addr: str, code: bytes, initial_balance: int = 0):
        self.accounts[addr] = {
            "balance": initial_balance,
            "storage": {},
            "code": code,
        }

    def call(self, from_addr: str, to_addr: str, calldata: bytes = b"",
             value: int = 0, gas: int = 100000):
        acct = self.accounts.get(to_addr)
        if acct is None:
            return {"status": "NO_ACCOUNT", "output": b""}
        if acct["balance"] < value:
            return {"status": "INSUFFICIENT", "output": b""}
        if value > 0:
            acct["balance"] += value
            if from_addr in self.accounts:
                self.accounts[from_addr]["balance"] -= value

        try:
            output = self._execute(acct, from_addr, calldata, value, gas)
            return {"status": "OK", "output": output}
        except Exception as e:
            return {"status": "REVERT", "error": str(e), "output": b""}

    def _execute(self, acct: dict, caller: str, calldata: bytes,
                 value: int, gas: int):
        code = acct["code"]
        storage = acct["storage"]
        stack = []
        memory = bytearray(1024)
        pc = 0
        output = b""

        def _pop():
            if not stack:
                raise ValueError("stack underflow")
            return stack.pop()

        def _push(v):
            stack.append(v % (2 ** 256))

        while pc < len(code):
            if gas <= 0:
                raise ValueError("out of gas")
            gas -= 1
            op = code[pc]; pc += 1

            if op == STOP:
                return output
            elif op == ADD:
                _push(_pop() + _pop())
            elif op == MUL:
                _push(_pop() * _pop())
            elif op == SUB:
                a, b = _pop(), _pop()
                _push((a - b) % (2 ** 256))
            elif op == DIV:
                a, b = _pop(), _pop()
                _push(0 if b == 0 else a // b)
            elif op == MOD:
                a, b = _pop(), _pop()
                _push(0 if b == 0 else a % b)
            elif op == LT:
                a, b = _pop(), _pop()
                _push(1 if a < b else 0)
            elif op == GT:
                a, b = _pop(), _pop()
                _push(1 if a > b else 0)
            elif op == EQ:
                _push(1 if _pop() == _pop() else 0)
            elif op == ISZERO:
                _push(1 if _pop() == 0 else 0)
            elif op == AND:
                _push(_pop() & _pop())
            elif op == OR:
                _push(_pop() | _pop())
            elif op == XOR:
                _push(_pop() ^ _pop())
            elif op == NOT:
                _push(~_pop())
            elif op == SHL:
                s, v = _pop(), _pop()
                _push(v << s)
            elif op == SHR:
                s, v = _pop(), _pop()
                _push(v >> s)
            elif op == CALLER:
                _push(int(hashlib.sha3_256(caller.encode()).hexdigest(), 16))
            elif op == CALLVALUE:
                _push(value)
            elif op == CALLDATALOAD:
                i = _pop()
                word = calldata[i:i+32].ljust(32, b"\x00")
                _push(int.from_bytes(word, "big"))
            elif op == CALLDATASIZE:
                _push(len(calldata))
            elif op == POP:
                _pop()
            elif op == MLOAD:
                i = _pop()
                word = memory[i:i+32].ljust(32, b"\x00")
                _push(int.from_bytes(word, "big"))
            elif op == MSTORE:
                i, v = _pop(), _pop()
                memory[i:i+32] = v.to_bytes(32, "big")
            elif op == SLOAD:
                k = _pop()
                _push(storage.get(k, 0))
            elif op == SSTORE:
                k, v = _pop(), _pop()
                storage[k] = v
            elif op == JUMP:
                pc = _pop()
                if not (0 <= pc < len(code)):
                    raise ValueError("bad jump")
            elif op == JUMPI:
                dest, cond = _pop(), _pop()
                if cond != 0:
                    pc = dest
                    if not (0 <= pc < len(code)):
                        raise ValueError("bad jump")
            elif op == PC:
                _push(pc - 1)
            elif op == JUMPDEST:
                pass
            elif PUSH1 <= op <= PUSH32:
                n = op - PUSH1 + 1
                data = code[pc:pc+n].ljust(n, b"\x00")
                _push(int.from_bytes(data, "big"))
                pc += n
            elif DUP1 <= op <= DUP16:
                n = op - DUP1 + 1
                if len(stack) < n:
                    raise ValueError("DUP underflow")
                _push(stack[-n])
            elif SWAP1 <= op <= SWAP16:
                n = op - SWAP1 + 1
                if len(stack) < n + 1:
                    raise ValueError("SWAP underflow")
                stack[-1], stack[-n-1] = stack[-n-1], stack[-1]
            elif op == RETURN:
                i, n = _pop(), _pop()
                output = bytes(memory[i:i+n])
                return output
            elif op == REVERT:
                raise ValueError("reverted")
            else:
                raise ValueError(f"unknown op {op:#x}")
        return output


def addr_hash(addr: str) -> str:
    return hashlib.sha3_256(addr.encode()).hexdigest()
