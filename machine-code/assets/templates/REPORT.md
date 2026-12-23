# NAME: one line, what it does

Run: `COMMAND`. Built with: `mc --version`, OS, assembler version.

| Claim | Number | How measured |
|---|---|---|
| Correct | N fuzz cases against ORACLE, 0 differ | `./race.sh --no-time` |
| Fast | paste the `report:` line of `mc race --report` | chip, load, rival and flags |
| At its floor | measured / floor, in cycles | `mc floor` |
| Small | bytes of code | `mc words` or `mc audit` |

- **Hand-written words:** which functions. **Assembly:** which parts. **From the OS:** window, audio, memory.
- **Why it is fast:** the layout, and the one instruction it led to.
- **Ties and losses:** sizes where the compiler was as good or better.
- **Not tested:** other chips, other inputs.
