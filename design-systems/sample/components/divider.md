# Divider

## Purpose

Dividers create a quiet boundary between two groups of content.
Spacing is usually a better separator, so dividers should be used sparingly.

## Variants

- `fullWidth`: separates sections inside a card or dialog.
- `inset`: separates list items that have a leading icon or avatar.
- `middle`: separates items inside a menu.
- `orientation="vertical"`: separates inline items in a toolbar.

## Rules

- Dividers must separate real groups and should not appear between every row.
- Do not use a divider directly next to a card border or a table border.
- Use flexItem when placing a vertical divider inside a row of items.
- Never colour a divider; the theme already sets its tone.
- A divider should only follow a heading when the heading introduces a long section.
- Always prefer Stack spacing over a divider when groups are already clearly distinct.

## Properties

- `orientation`: horizontal, vertical
- `variant`: fullWidth, inset, middle

## Theme

- The Divider must take its colours from the theme palette and never from hard-coded hex values.
- Corner radius on a Divider must come from the theme shape and should not be overridden.
- Margins and padding around a Divider should use the theme spacing scale instead of raw pixels.
- Text inside a Divider should use a Typography variant from the theme and must not set font sizes by hand.

## Example

```jsx
<Stack spacing={2}>
  <Typography variant="h6">Account</Typography>
  <Typography variant="body2">Update your name and contact details.</Typography>
  <Divider />
  <Typography variant="h6">Security</Typography>
</Stack>
```
