# Any language

> **Personal layer**: the user's conventions for code in any language. A copy in your private
> companion replaces this file alone.

- **Doc comments**: every export and interface member has one, in the language's own doc-comment
  format (`/** */` in TypeScript, not a `//` line), even when a `//` comment's text is already
  good. Each is **shorter than the thing it documents**: coverage is the rule, length is the failure
  mode. Keep only what a reader can't recover from the code.
- **Naming**: use the design-system and domain vocabulary already in the codebase (prefer the UI
  kit's existing noun), and watch for a new name colliding with a domain type name.
