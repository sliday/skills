# Visual hierarchy

Read this before you style or review any screen. A flat screen is the most common fault in generated UI: every title is bold, every button is filled, every text is the same dark gray, and nothing leads. Work through the steps in order. Rank first, style second.

## 1. Rank the content

Before any CSS, write the ranked list for the screen. Keep it: step 4 compares the result with it.

```text
1  the one thing the user came for (a value, a title, or the primary action)
2  two to four things that support the decision
3  everything else: labels, metadata, help text, secondary actions
```

- **Working screen or landing page?** On a working screen (form, catalog, search, editor, dashboard) level 1 is the first step of the task: the first field, the results, the number. The brand name and the page title are level 2 at most: keep them under about 40px on a desktop and never above twice the section titles. Only a landing page may lead with a big headline.
- One item at level 1. If two items claim it, the screen has two jobs: split it, or choose.
- Most content is level 3. If more than about a third sits at levels 1 and 2, rank again.
- Rank by what the user needs, not by what the data model calls a title. In a metric card the number is level 1 and its name is level 3.

## 2. Spend the levers in this order

| Order | Lever | How to use it |
| --- | --- | --- |
| 1 | Remove or quiet | Delete what nobody needs. Then make level 3 lighter before you make level 1 louder |
| 2 | Space and position | More space around level 1. Less space inside a group than between groups. Level 1 at the start of the reading path |
| 3 | Text color | Three neutral roles: primary (near black), secondary, tertiary. The lightest still holds 4.5:1 |
| 4 | Weight | Two weights: 400 and 600. A third (500) only for table lead cells or controls |
| 5 | Size | Last. A new size only when weight and color cannot separate the levels |
| 6 | Accent color and fill | The primary action, links, and status. Not titles, not icons for decoration |

Untitled UI and Practical UI agree on the core of this. Untitled UI: a hierarchy usually wants a weight change and a color change before it wants another size. In its open source components, title and support text are most often the same 14px: the title is semibold and primary, the support text is regular and tertiary. Practical UI: only regular and bold, one primary action as the most prominent element, brand color only on what is interactive.

Use at least two levers between neighboring levels. One small step in one lever (14px next to 16px, 500 next to 600) reads as a mistake, not as a level.

## 3. Patterns

Copy the relation between the parts; take the exact values from the project's tokens.

| Pattern | Leads | Supports | Quiet |
| --- | --- | --- | --- |
| Page header | Title 24/600 primary | One line 14 to 16/400 tertiary | Actions at the end: one filled, the others text; on a phone, below the content or in a menu |
| Section or card header | Title 16 to 18/600 primary | Count or summary 14/400 tertiary | Only actions that act on this card, none filled if the page has a primary |
| Metric card | Value 24 to 30/600 primary | Change 14/500 with an arrow or sign, status color | Name 14/400 to 500 tertiary, above the value |
| Table | First column 14/500 to 600 primary | Other cells 14/400 tertiary, numbers aligned to the end | Column headers 12/400 to 500 tertiary, row actions as text or icons |
| List row | Name 14/600 primary | Detail 14/400 tertiary | Time and metadata 12 to 14/400 tertiary, at the end |
| Form | Section title 16/600 | Labels 14/500 secondary, always visible | Help text 14/400 tertiary. One filled submit |
| Dialog | Question or title 18/600 | Consequence 14/400 tertiary | Cancel outline, one filled action |
| Pricing or option cards | Name and price of the recommended option | Two or three differences that matter | Shared features, once, below the cards |

Common faults behind a flat screen, or one that leads with the wrong thing:

- **Every row has a filled button.** The column of buttons becomes level 1. Use text or icon actions, or make the row itself the link.
- **Three to five equal cards at the top.** Nothing leads. Make one larger, or cut the row to the numbers someone checks daily.
- **A neutral number louder than the bad news about it.** When the news is "0.15M over budget", that line leads and the total supports it.
- **All urgent items look equal.** Put the most serious one first and give it one more lever than the rest.
- **Rows that hide their action.** Quiet is not invisible: a row that opens needs a chevron, or a name styled as a link.
- **Labels louder than values.** Uppercase, bold, or colored labels over plain values. Swap the treatment.
- **A brand name or headline larger than the task.** It wins the blur test and still loses the user: the eye lands on a name they already know. Give the size back to the first step.
- **Emphasis that pushes the task down.** Space and size cost height. The first step, and the start of the content below it, stay in the first view at desktop and mobile size.
- **Controls that lost their shape.** Quiet, but recognizable: search looks like a field, a filter has an arrow, a disabled button keeps a solid shape (a dashed outline reads as a drop zone).
- **A box around everything. Borders and backgrounds are loud. Group with space first, then a line, then a box.
- **Badges and icons with color on every item.** Color only the status that needs action.
- **Quiet text made too faint.** Tertiary text under 4.5:1 is a different fault, not a stronger hierarchy.

## 4. Prove it on the rendered page

Do this for each main screen, in light and dark mode, at desktop and mobile width.

1. **Measure.** Run `scripts/hierarchy-audit.js` as an expression in the page (it only reads). With Playwright: `await page.evaluate(fs.readFileSync(path, 'utf8'))`. Fix each flag or write down why it stays. A landing page may repeat its one primary action in the header and the hero.
2. **Compare the order.** `loudest` lists text and solid buttons, most prominent first. It is an estimate from size, weight and contrast; it does not see position, space or images. Level 1 must be at the top, and no level 3 item may stand above a level 2 item.
3. **Blur.** Add `html{filter:blur(6px) grayscale(1)}`, take a screenshot, and look at it. Name the first three things you see before you look at the ranked list. If they are not levels 1 and 2, or if you see several equal dark shapes, go back to step 2.
4. **Quiet pass.** Take one element of level 3 at a time and make it one step quieter. Stop when the screen gets worse.

Done when: the flags are zero or explained, and the blurred screenshot shows level 1 first, and level 1 is the task, not the logo.

## Sources

- Practical UI, Adham Dannaway: https://www.adhamdannaway.com/blog/ui-design/ui-design-tips (tips 4, 6, 13, 14)
- Untitled UI, typography: https://www.untitledui.com/components/typography-styles
- Untitled UI, buttons: https://www.untitledui.com/components/buttons
- Untitled UI, metrics: https://www.untitledui.com/components/metrics
- Untitled UI, tables: https://www.untitledui.com/blog/create-tables-in-figma
- Untitled UI React, MIT: https://github.com/untitleduico/react
