# Slidev

Inspect the relevant `slides.md`, frontmatter, layouts, components, assets, and
package scripts. Reuse the project's package manager, Node version, theme, fonts,
and commands; a local edit needs only its affected dependencies.

- Use valid Markdown slide separators and frontmatter.
- Put deck-wide CSS in `style.css`, `styles/index.css`, or shared layouts, with
  selectors under `.slidev-layout`. A Markdown `<style>` block affects only its
  own slide, so a single-file deck must carry needed styles on each slide.

Build or export with the project's existing scripts. Common direct commands:

```bash
slidev slides.md
slidev build
slidev export
slidev export --format pptx
```

## Primary references

- [Slidev: getting started](https://sli.dev/guide/)
- [Slidev: CLI](https://sli.dev/builtin/cli)
- [Slidev: exporting](https://sli.dev/guide/exporting)
