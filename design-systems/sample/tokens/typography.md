# Typography

## Overview

Text uses one type family, Roboto, and a short scale. Hierarchy is created with the variant, not with custom sizes or weights.

## Scale

- `h5`: the page title, once per screen.
- `h6`: section titles inside a page or card.
- `subtitle1`: the title of a list item or a small block.
- `body1`: normal paragraphs and main content.
- `body2`: supporting text, descriptions and table cells.
- `caption`: timestamps, notes and legal text.

## Rules

- Screens must not use the h1 or h2 variants because the app shell already owns the top level.
- The page title must use h5 and should appear exactly once per screen.
- Section titles should use h6 and must not skip back to a larger variant.
- Never set fontSize, fontWeight or fontFamily by hand; choose the variant that matches the role.
- Use `color="text.secondary"` for supporting text and avoid greys written by hand.
- Do not write whole sentences in capitals; the theme does not transform text.
- Keep line length under about 75 characters for paragraphs and avoid centring long text.

## Example

```jsx
<Stack spacing={1}>
  <Typography variant="h5">Account</Typography>
  <Typography variant="body2" sx={{ color: 'text.secondary' }}>
    Manage your profile and sign-in details.
  </Typography>
</Stack>
```
