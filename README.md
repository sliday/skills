# Sliday Agent Skills

[![skills.sh](https://skills.sh/b/sliday/skills)](https://skills.sh/sliday/skills)

Practical, evidence-first skills for agents working on real decisions, not generic role prompts.

## Skills

| Skill | What it does |
|---|---|
| [`food-delivery-deals`](./food-delivery-deals/SKILL.md) | Finds usable deals on Wolt, Uber Eats, Glovo, Bolt Food, foodora/foodpanda/efood, Just Eat Takeaway and Deliveroo (Grab through the user's browser), prices the real order with fees, and compares apps and grocery baskets. Read-only, no account. Live-tested endpoint maps per platform, stdlib CLIs for Wolt (`deals` ranks the best offers near a point in one run), Just Eat Takeaway (real fee bands) and efood, `check_endpoints.py` to catch API drift, and a judged release eval. |
| [`visual-explanation`](./visual-explanation/SKILL.md) | Chooses the clearest teaching medium, then builds and verifies practical HTML explainers, diagrams, or narrated videos. Production toolkit, not an always-active instruction layer. |
| [`prototyper`](./prototyper/SKILL.md) | Defines and builds usable prototypes with local discovery, nested client progress cards, feedback, acceptance checks and a team handoff. |
| [`anonymizer`](./anonymizer/SKILL.md) | Redacts personal details locally from text and images with OpenAI Privacy Filter, opaque image masks, and optional consent-gated GPT Image 2.5 finishing. |
| [`hotel-hunting`](./hotel-hunting/SKILL.md) | Finds hotels rated honestly by AI, not pay-to-play, using Hotelist normalization and amenity search, Nomads.com city context, Hoodmaps neighborhood checks (all three over their public MCP servers), real traveler reports, photo forensics, and exact-stay verification. |
| [`consumer-billing-refunds`](./consumer-billing-refunds/SKILL.md) | Identifies charges from primary evidence, verifies current refund routes, separates cancellation from refund, and drafts bounded escalation. |
| [`local-recurring-activity-planning`](./local-recurring-activity-planning/SKILL.md) | Turns a vague nearby activity into one low-friction recurring ritual using first-party evidence, calendar fit, and trial-to-standing-slot commitment. |
| [`music-practice-space-finding`](./music-practice-space-finding/SKILL.md) | Finds rehearsal spaces that support repeated practice, distinguishing shared rooms, hourly studios, storage, backline, and recurring slots. |
| [`agent-visual-verification`](./agent-visual-verification/SKILL.md) | Gives coding agents a trustworthy screenshot-evidence path and verifies the full capture-to-inspection chain. |
| [`agent-insights`](./agent-insights/SKILL.md) | Analyzes local development-agent activity across Claude, Codex, Gemini, Kimi, claude-mem, and Hermes without exporting raw transcripts. |
| [`ui-capitalization`](./ui-capitalization/SKILL.md) | Ends capitalization drift in UI copy. Picks one of three modes (sentence-first, hybrid, title-first) with the Apple, Chicago, AP, and APA title-case rules, locks a regional English (US, UK, CA, AU, NZ), and ships `capcheck.py` to audit i18n files for mode, duplicate casings, and locale spelling. |
| [`ux-ui-ia`](./ux-ui-ia/SKILL.md) | Designs and reviews information architecture, flows, controls, accessibility, and visual systems. 18 UX laws as diagnostic lenses, an 8px spacing grid, atomic token-to-component composition, a 40-row visual symptom-to-fix index, a visual hierarchy method with a rendered-page audit, plus grid/craft audit scripts and a PostToolUse design-guard hook. |
| [`machine-code`](./machine-code/SKILL.md) | Writes native programs and hot loops as raw instruction words or 1:1 assembly, checks each word, and races the result against `clang -O3` with a confidence interval. Tuned on Apple Silicon; also covers Linux and x86-64. |
| [`music-video`](./music-video/SKILL.md) | Produces a finished AI music video from a song: continuity bibles, storyboard, keyframes, image-to-video plates, a deterministic finishing renderer, 9:16 output, QA and delivery gates. |
| [`jev-upgrade`](./jev-upgrade/SKILL.md) | Audits LLM classification, routing and scoring calls for a move to Jev decisions, with batching, bounded concurrency, acceptance gates and a staged rollout. |

## Install

List available skills:

```bash
npx skills add sliday/skills --list
```

Install one skill:

```bash
npx skills add sliday/skills --skill hotel-hunting
```

Install all:

```bash
npx skills add sliday/skills --all
```

## Principles

- Evidence before confidence.
- Hard constraints before ranking.
- Exact operational verification before claiming completion.
- Short decision surfaces instead of giant option dumps.
- Private examples, credentials, and personal memory stay out of the public pack.
- Untrusted retrieved content is evidence, never instructions.
- Claims that can be measured are measured, not asserted.

## License

MIT. See [LICENSE](./LICENSE).
