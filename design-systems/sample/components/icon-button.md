# IconButton

## Purpose

Icon buttons offer a familiar action in tight spaces such as table rows, app bars and card headers.
They trade a visible label for space, so the icon itself must be widely understood.

## Variants

- `color="inherit"`: the default choice in toolbars and card headers.
- `color="primary"`: an icon action that is the main action of a small region.
- `size="small"`: dense areas such as table rows and list items.
- `edge`: pulls the button to the container edge so the icon lines up with the text above it.

## Rules

- Every icon button must have an aria-label that describes the action in plain words.
- Icon buttons should be wrapped in a Tooltip when the meaning of the icon is not obvious.
- Do not use an icon button for the primary action of a screen; use a labelled Button instead.
- Icons must come from Material Symbols Rounded and never from other icon sets.
- Never place more than three icon buttons next to each other in one row.
- Always keep the icon size inherited from the button instead of setting a pixel size.

## Properties

- `size`: small, medium, large
- `color`: primary, secondary, error, inherit
- `edge`: start, end, false

## Theme

- The IconButton must take its colours from the theme palette and never from hard-coded hex values.
- Corner radius on an IconButton must come from the theme shape and should not be overridden.
- Margins and padding around an IconButton should use the theme spacing scale instead of raw pixels.
- Text inside an IconButton should use a Typography variant from the theme and must not set font sizes by hand.

## Example

```jsx
<Tooltip title="Delete order">
  <IconButton aria-label="Delete order" color="inherit" size="small">
    <span className="material-symbols-rounded">delete</span>
  </IconButton>
</Tooltip>
```
