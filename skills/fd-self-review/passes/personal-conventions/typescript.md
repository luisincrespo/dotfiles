# TypeScript

> **Personal layer**: the user's TypeScript conventions. A copy in your private companion replaces
> this file alone.

- **Strict equality**: `!== undefined`, not `!= null`.
- **No non-null assertions**, and no `void`-operator fire-and-forget.
- **Interfaces and props**: required members before optional ones, and `readonly` props.
- **JSDoc tags**: a function's JSDoc has a `@param` for each parameter and a `@returns`, each with a
  description. They're coverage: keep each short rather than leaving one out.
