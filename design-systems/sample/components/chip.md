# Chip

## Purpose

Chips show short pieces of metadata such as a status, a category or an applied filter.
They can be static labels or interactive when they are clickable or deletable.

## Variants

- `filled`: statuses such as Paid or Overdue.
- `outlined`: tags and categories with lower emphasis.
- `color="success"` and `color="error"`: positive and negative statuses.
- `onDelete`: applied filters that people can remove.

## Rules

- Chip labels must be one to three words and should never wrap onto a second line.
- Status chips should use the same colour for the same status on every screen.
- Do not rely on colour alone; the label must name the status.
- Use size="small" inside tables and lists.
- Never use a chip as a replacement for a button.
- Avoid showing more than six chips in one row; summarise the rest.

## Properties

- `variant`: filled, outlined
- `size`: small, medium
- `color`: default, primary, secondary, error, success

## Theme

- The Chip must take its colours from the theme palette and never from hard-coded hex values.
- Corner radius on a Chip must come from the theme shape and should not be overridden.
- Margins and padding around a Chip should use the theme spacing scale instead of raw pixels.
- Text inside a Chip should use a Typography variant from the theme and must not set font sizes by hand.

## Example

```jsx
<Stack direction="row" spacing={1}>
  <Chip label="Paid" color="success" size="small" />
  <Chip label="Overdue" color="error" size="small" />
  <Chip label="Design" variant="outlined" size="small" onDelete={() => {}} />
</Stack>
```
