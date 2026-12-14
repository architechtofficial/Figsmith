# Colors

## Overview

Colour comes from the theme palette. Each palette role has one job, which makes the meaning of a colour consistent across screens.

## Palette roles

- `primary`: the brand colour, used for the main action, selected states and links.
- `secondary`: a supporting accent used sparingly for highlights that are not actions.
- `error`: failures, validation messages and destructive actions.
- `warning`: cautions that need attention but do not block the task.
- `info`: neutral, helpful messages.
- `success`: completed actions and positive statuses.
- `text.primary` and `text.secondary`: main and supporting text.
- `background.default` and `background.paper`: the page and its surfaces.

## Rules

- Colours must be referenced by palette name such as `primary.main` and never written as hex values.
- Never use the secondary colour for buttons that compete with the primary action.
- Colour must never be the only way to show a status; always add a label or an icon.
- Use `text.secondary` for supporting text instead of changing the opacity by hand.
- Do not use the error colour for anything that is not a problem or a destructive action.
- Backgrounds should stay on the default and paper tones; avoid tinted page sections.
- Always check that text on a coloured background meets a contrast ratio of 4.5 to 1.

## Example

```jsx
<Stack direction="row" spacing={1} sx={{ alignItems: 'center' }}>
  <span className="material-symbols-rounded">check_circle</span>
  <Typography variant="body2" sx={{ color: 'success.main' }}>Payment received</Typography>
</Stack>
```
