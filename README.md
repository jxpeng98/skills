# Skills

The default bundle contains five skills in four plugins. Faculty Tools is
available separately for teaching and assessment.

| Plugin | Skill | Use it for |
| --- | --- | --- |
| Dev Tools | [`app-store-release`](plugins/dev-tools/skills/app-store-release/SKILL.md) | Apple app distribution, TestFlight and App Store Connect automation |
| Dev Tools | [`rust-windows-cross-build`](plugins/dev-tools/skills/rust-windows-cross-build/SKILL.md) | Rust builds for Windows x64 on Apple Silicon and validation in Parallels |
| Presentation Tools | [`presentation-tool`](plugins/presentation-tools/skills/presentation-tool/SKILL.md) | Slidev, editable PowerPoint, Beamer and accompanying handouts |
| Productivity | [`empirical-research`](plugins/productivity/skills/empirical-research/SKILL.md) | Acceptance criteria, experiments and adoption decisions |
| Writing Tools | [`humanizer`](plugins/writing-tools/skills/humanizer/SKILL.md) | Chinese and English paragraph flow, interface instructions and evidence reporting |

## Installation

Choose the four plugins above in the [marketplace](https://github.com/jxpeng98/skillsplace)
or unpack `default-plugins.zip` from [releases](https://github.com/jxpeng98/skills/releases).
The bundle contains separate plugin directories. Individual archives and
`all-plugins.zip` (including Faculty Tools) remain available.

To try a plugin from this checkout, run `claude --plugin-dir ./plugins/productivity`
or `agy plugin install ./plugins/productivity`. Hermes installs individual
skills from the published tap.

```sh
hermes skills tap add jxpeng98/skills
hermes skills search humanizer
hermes skills install jxpeng98/skills/humanizer
```

## Optional teaching skill

Install `faculty-tools.zip` separately or load the plugin for a session with
`claude --plugin-dir ./plugins/faculty-tools`. In Codex, invoke
[`$teaching-and-assessment`](plugins/faculty-tools/skills/teaching-and-assessment/SKILL.md)
explicitly for lesson plans, standalone handouts, rubrics or new student
feedback. The plugin disables implicit invocation in Codex.

The top-level Hermes tap mirrors the default five. To add teaching from
the published repository, install its plugin source directly.

```sh
hermes skills install jxpeng98/skills/plugins/faculty-tools/skills/teaching-and-assessment
```

You can also run the [timing](plugins/faculty-tools/skills/teaching-and-assessment/scripts/check_timing.py)
and [weight](plugins/faculty-tools/skills/teaching-and-assessment/scripts/check_weights.py)
checks independently. For a wording-only edit of existing feedback,
`humanizer` keeps the instructor's advice intact. Handle routine messages directly.

## Updating saved prompts

Retired names have no aliases. Replace explicit calls and update standalone
installs when switching to this catalog.

| Previous entry | Where the work goes |
| --- | --- |
| `course-planner`, `student-assessment`, `assignment-brief`, `feedback-writer` | Optional `teaching-and-assessment` |
| `design-principles`, `project-goals` | Keep agreed priorities and targets in project records. Use `empirical-research` to define tests and evaluate proposals. |
| `app-store-connect-api`, `slidev-slides`, `rewrite-for-clarity` | `app-store-release`, `presentation-tool`, `humanizer` respectively |
| `release-readiness`, `repo-boundary-review` | Repository checks, release workflow and ownership rules |
| `change-notes`, `commit-message`, `pr-description` | Git preferences and PR templates. Optional local checks remain below. |
| `systematic-debugging`, `change-review`, `decide-between-options`, `grill-me` | Ask directly with the relevant code, evidence or constraints. |
| `faculty-writing`, `faculty-email`, `meeting-synthesizer`, `statement-drafter`, `summarize-material` | Ask directly with the source material and required format. |

From the repository root, `python scripts/check_subject.py` reads a commit
header on stdin and checks the default type and syntax.
`python scripts/check_template.py TEMPLATE DRAFT` compares ordered level-two
headings. These tools are independent of the distributed plugins.

## Cross-agent checks

Each plugin ships one set of skills. Keep task guidance in `SKILL.md`, with
optional helpers and references beside it. The platform manifests and Codex
UI metadata describe the same workflows.

With the CLIs installed, run `python evals/check_agents.py` for a local
discovery check. It compares [Codex workspace skills](https://developers.openai.com/codex/app-server/),
[Claude Code plugin names and skills](https://code.claude.com/docs/en/plugins/manifest-reference)
and [Antigravity plugin skill counts](https://antigravity.google/docs/plugins/?tab=cli)
without submitting model requests. Use `--agent codex`, `--agent claude` or
`--agent agy` to check one CLI.

For answer quality, `python evals/run_skills.py ablate --help` describes
model-backed comparisons against a no-skill baseline. Pin `--model` and use
separate output directories for each agent, model and comparison mode.

| Mode | Skills available to the agent |
| --- | --- |
| `--full` | All snapshot plugins. The agent chooses freely and finishes the task. |
| `--natural` | Only the scenario's candidates, with the same prompt in both runs. |
| `--inline` | Only the expected skill's text in the prompt, for self-contained advice. |
| Default | Only the expected skill, requested by name. |

Apply the same checks even when the agent answers directly. Use `--full`
or `--natural` when the task depends on bundled references or scripts.
Run `python evals/run_skills.py compare RUN_DIR` to export `skill-loading.tsv`
even before judging. Compare tool calls, execution attempts, elapsed time
and reported tokens within the same client. A missing first skill can still
mean other tools ran. Blank measurements indicate unavailable data.

## Credits And References

These skills are local adaptations, not vendored copies. Reference sources are
credited here so future changes can preserve intent and update behavior when the
upstream guidance changes.

| Area | Reference |
| --- | --- |
| Skill structure and `SKILL.md` conventions | [OpenAI: Build skills](https://learn.chatgpt.com/docs/build-skills) and the [Open Agent Skills specification](https://openagentskills.dev/docs/specification). |
| Codex plugin packaging | [OpenAI Academy: Plugins and skills](https://openai.com/academy/codex-plugins-and-skills/) and the local Codex plugin manifest conventions used by this repository. |
| Claude Code plugin packaging | [Claude Code plugin docs](https://code.claude.com/docs/en/plugins) and [plugin reference](https://code.claude.com/docs/en/plugins-reference). |
| Antigravity plugin packaging | [Google Antigravity plugins documentation](https://antigravity.google/docs/plugins) and [CLI plugins documentation](https://antigravity.google/docs/cli-plugins). |
| Hermes skill tap packaging | [Hermes Creating Skills](https://hermes-agent.nousresearch.com/docs/developer-guide/creating-skills) and [Hermes Skills System](https://github.com/NousResearch/hermes-agent/blob/main/website/docs/user-guide/features/skills.md). |
| Git checks | Based on [Conventional Commits 1.0.0](https://www.conventionalcommits.org/en/v1.0.0/) and GitHub Docs on [helping others review your changes](https://docs.github.com/en/pull-requests/collaborating-with-pull-requests/getting-started/helping-others-review-your-changes). |
| `rust-windows-cross-build` | Based on [Rust Windows MSVC target support](https://doc.rust-lang.org/rustc/platform-support/windows-msvc.html), [`cargo-xwin`](https://github.com/rust-cross/cargo-xwin), [Microsoft's Windows on Arm emulation guidance](https://learn.microsoft.com/windows/arm/apps-on-arm-x86-emulation), and [Parallels Windows 11 Arm guidance](https://kb.parallels.com/125375). |
| `app-store-release` | Derived from an end-to-end release workflow; grounded in [Apple App Store Connect Help](https://developer.apple.com/help/app-store-connect/), [App Review Guidelines](https://developer.apple.com/app-store/review/guidelines/), and applicable license texts linked in its references. |
| `presentation-tool` | Informed by GitHub projects and skill patterns from [`ghanemja/stencil`](https://github.com/ghanemja/stencil), [`scanny/python-pptx`](https://github.com/scanny/python-pptx), [`gitbrent/PptxGenJS`](https://github.com/gitbrent/PptxGenJS), [`josephwright/beamer`](https://github.com/josephwright/beamer), [`marp-team/marp`](https://github.com/marp-team/marp), and [`quarto-dev/quarto-cli`](https://github.com/quarto-dev/quarto-cli). |
| `presentation-tool` Slidev workflow | Based on official Slidev documentation: [Getting Started](https://sli.dev/guide/), [CLI](https://sli.dev/builtin/cli), and [Exporting](https://sli.dev/guide/exporting). |
| `empirical-research` | Inspired by [Lauren's approach to project principles, goals and empirical checks](https://x.com/poteto/status/2137630422595231887). |
| `teaching-and-assessment`, `humanizer` | Local teaching and editing workflows. |
