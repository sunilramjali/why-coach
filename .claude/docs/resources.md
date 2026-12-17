# Hackathon resources

Kit: https://github.com/malgamves/cottage-classico (README = "Cottage Clásico '26: the Hack Night kit", 17 Dec 2026).
Local copy of Temporal's Durable AI index: `resource/temporal.md`.

## Rules (from the kit)
- Solo. Hacking 14:45 → **submit by 17:45** via the Luma-email form: **one link, a repo OR a live URL**.
- Judging 2 min/builder, show it working, no slides. Criteria: works / matchday / tech used well / creative. Partner's wish breaks ties.
- Temporal prize: $700 Amazon gift card + $150 Temporal Cloud credits. ClickHouse + Langfuse awards: Tottenham v Fulham tickets (6 Jan).

## Credits & signups
| Sponsor | Link | Notes |
|---|---|---|
| Anthropic | https://platform.claude.com/offers/7a128b03-ff28-450b-ae89-d2db0d445351 | $200 credits; claim by end of Fri 18 Dec |
| ClickHouse | https://clickhou.se/london-hack | Free Cloud; also sql.clickhouse.com, github.com/ClickHouse/mcp-clickhouse, `npx skills add clickhouse/agent-skills` |
| Langfuse | https://langfuse.com | Free Cloud account + keys |
| Temporal | https://temporal.io/get-cloud or `temporal server start-dev` | Docs https://docs.temporal.io |

## Temporal + Claude Code (from docs.temporal.io/with-ai)
- Plugin: `/plugin marketplace add temporalio/claude-temporal-plugin` then `/plugin install temporal@temporal-marketplace`, restart.
- Docs MCP: `claude mcp add --transport http temporal-docs https://docs.temporal.io/api/mcp` (project scope → `.mcp.json`).
- "Vercel" in temporal.md = the **Vercel AI SDK** (TypeScript library, `@temporalio/vercel-ai-sdk`), not Vercel hosting. Our stack is Python → not used.
- Claude Agent SDK integration (`temporalio-claude-agent-sdk`, pre-release) drives a full Claude Code agent with tools — overkill for one short card. We use a plain Anthropic SDK call in an activity.
- Temporal workers are long-running pollers → they can't run on Vercel serverless hosting.

## Football data (kit list) — we use StatsBomb only (settled)
StatsBomb open-data (non-commercial), Transfermarkt datasets, FPL API, football-data.co.uk, Wyscout (figshare), SkillCorner, Metrica, SoccerNet, openfootball, football-data.org (token), TheSportsDB (key "123"), TfL API.
