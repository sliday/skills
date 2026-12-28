# NAME: one line, what it does

Run: `COMMAND`. Built with: `mc --version`, OS, assembler version.

| Claim | Number | How measured |
|---|---|---|
| Correct | tested: N fuzz cases against ORACLE, 0 differ | `./race.sh --no-time` |
| The test can see a bug | N of M broken copies noticed, 0 NOT RUN | `./race.sh --mutate` |
| Right for all inputs | PROVED for the piece PIECE under the condition CONDITION, or: not proved, fuzz only | `references/prove-no-fault.md` |
| Stays in its memory, ends | proved for all inputs under the contract CONTRACT, or: not proved | `references/prove-no-fault.md` |
| Fast | paste the `report:` line of `mc race --report` | chip, load, rival and flags |
| At its floor | measured / floor, in cycles | `mc floor` |
| Small | bytes of code | `mc words` or `mc audit` |

- **Hand-written words:** which functions. **Assembly:** which parts. **From the OS:** window, audio, memory.
- **Why it is fast:** the layout, and the one instruction it led to.
- **Ties and losses:** sizes where the compiler was as good or better.
- **Each instruction no test notices:** why it is right to leave it.
- **Yardstick changes:** each change to the oracle, the signature or a tolerance after the first red race, with its reason. None: say none.
- **Not tested:** other chips, other inputs. A check that could not run is "not run".
