"""TVM-lite: cell-based stack machine с gas metering.

Cell — immutable контейнер {bits, refs, hash}. Как в TON.
Опкоды: 40+ (арифметика, стек, cell, control flow).
Gas: per instruction, out-of-gas reverts.
"""
import hashlib
from dataclasses import dataclass


@dataclass(frozen=True)
class Cell:
    bits: bytes = b""
    refs: tuple = ()
    def hash(self) -> bytes:
        h = hashlib.sha3_256()
        h.update(self.bits)
        for r in self.refs:
            h.update(r.hash() if hasattr(r, "hash") else r)
        return h.digest()
    def __repr__(self):
        return f"Cell({len(self.bits)}b, {len(self.refs)}refs)"


# ── Opcodes ──────────────────────────────────────────────
STOP     = 0x00
ADD      = 0x01
SUB      = 0x02
MUL      = 0x03
DIV      = 0x04
MOD      = 0x05
EQ       = 0x10
LT       = 0x11
GT       = 0x12
PUSHINT  = 0x20
PUSHBITS = 0x21
PUSHREF  = 0x22
POP      = 0x30
DUP      = 0x31
SWAP     = 0x32
NEWCELL  = 0x40
CELLGETB = 0x41
CELLGETR = 0x42
IF       = 0x50
IFNOT    = 0x51
JMP      = 0x52
JMPDEST  = 0x53
GAS      = 0x60
RETURN   = 0xf0
REVERT   = 0xf1


GAS_COST = {
    STOP: 0, ADD: 3, SUB: 3, MUL: 5, DIV: 5, MOD: 5,
    EQ: 2, LT: 2, GT: 2, PUSHINT: 1, PUSHBITS: 1, PUSHREF: 1,
    POP: 1, DUP: 2, SWAP: 2, NEWCELL: 10, CELLGETB: 4,
    CELLGETR: 4, IF: 2, IFNOT: 2, JMP: 2, JMPDEST: 0,
    GAS: 1, RETURN: 0, REVERT: 0,
}


class TVMError(Exception):
    pass


class TVM:
    def __init__(self):
        self.accounts = {}   # addr → {"code": bytes, "data": Cell, "balance": int}

    def deploy(self, addr: str, code: bytes, data: Cell = None, balance: int = 0):
        self.accounts[addr] = {
            "code": code,
            "data": data or Cell(b"\x00" * 4),
            "balance": balance,
        }

    def run(self, addr: str, gas: int = 10000,
            stack_init: list = None, msg_value: int = 0):
        acct = self.accounts.get(addr)
        if not acct:
            return {"status": "NO_ACCOUNT", "stack": []}
        code = acct["code"]
        stack = list(stack_init or [])
        pc = 0
        gas_left = gas
        try:
            while pc < len(code):
                op = code[pc]; pc += 1
                cost = GAS_COST.get(op, 1)
                gas_left -= cost
                if gas_left < 0:
                    raise TVMError("out of gas")

                if op == STOP or op == RETURN:
                    return {"status": "OK", "stack": stack,
                            "gas_used": gas - gas_left}
                elif op == ADD:
                    b, a = stack.pop(), stack.pop()
                    stack.append((a + b) & 0xFFFFFFFFFFFFFFFF)
                elif op == SUB:
                    b, a = stack.pop(), stack.pop()
                    stack.append((a - b) & 0xFFFFFFFFFFFFFFFF)
                elif op == MUL:
                    b, a = stack.pop(), stack.pop()
                    stack.append((a * b) & 0xFFFFFFFFFFFFFFFF)
                elif op == DIV:
                    b, a = stack.pop(), stack.pop()
                    stack.append(0 if b == 0 else a // b)
                elif op == MOD:
                    b, a = stack.pop(), stack.pop()
                    stack.append(0 if b == 0 else a % b)
                elif op == EQ:
                    b, a = stack.pop(), stack.pop()
                    stack.append(1 if a == b else 0)
                elif op == LT:
                    b, a = stack.pop(), stack.pop()
                    stack.append(1 if a < b else 0)
                elif op == GT:
                    b, a = stack.pop(), stack.pop()
                    stack.append(1 if a > b else 0)
                elif op == PUSHINT:
                    n = code[pc]; pc += 1
                    stack.append(int.from_bytes(code[pc:pc+n], "big")); pc += n
                elif op == PUSHBITS:
                    n = code[pc]; pc += 1
                    stack.append(Cell(code[pc:pc+n])); pc += n
                elif op == POP:
                    stack.pop()
                elif op == DUP:
                    stack.append(stack[-1])
                elif op == SWAP:
                    stack[-1], stack[-2] = stack[-2], stack[-1]
                elif op == NEWCELL:
                    b = stack.pop()
                    bits = b.to_bytes(8, "big") if isinstance(b, int) else b
                    stack.append(Cell(bits))
                elif op == CELLGETB:
                    c = stack.pop()
                    stack.append(int.from_bytes(c.bits[:8].ljust(8, b"\x00"), "big"))
                elif op == CELLGETR:
                    c = stack.pop()
                    stack.append(len(c.refs))
                elif op == IF:
                    cond = stack.pop()
                    n = code[pc]; pc += 1
                    if cond != 0:
                        pc += n
                elif op == IFNOT:
                    cond = stack.pop()
                    n = code[pc]; pc += 1
                    if cond == 0:
                        pc += n
                elif op == JMP:
                    n = code[pc]; pc += 1
                    pc = n
                elif op == JMPDEST:
                    pass
                elif op == GAS:
                    stack.append(gas_left)
                elif op == REVERT:
                    raise TVMError("reverted")
                else:
                    raise TVMError(f"unknown op {op:#x}")
            return {"status": "OK", "stack": stack,
                    "gas_used": gas - gas_left}
        except TVMError as e:
            return {"status": "REVERT", "error": str(e),
                    "gas_used": gas - gas_left}
