# Switch

## Purpose

Switches turn a single setting on or off and the change takes effect right away.
They are best for preferences and feature flags on settings screens.

## Variants

- `size="medium"`: the default for settings lists.
- `size="small"`: dense lists and table rows.
- Use a Checkbox instead when the choice only applies after pressing a save button.

## Rules

- A switch must be wrapped in a FormControlLabel so the label is part of the click target.
- Labels should name the setting itself, not the action, such as Email notifications.
- Do not use a switch inside a form that needs a submit button to apply the change.
- Never show a switch without a visible label, except inside a table with a column header.
- Always place the label on the same row; use labelPlacement="start" in settings lists.
- Switch colour should be primary and must not signal success or failure.

## Properties

- `color`: primary, secondary
- `size`: small, medium
- `labelPlacement`: start, end, top, bottom

## Theme

- The Switch must take its colours from the theme palette and never from hard-coded hex values.
- Corner radius on a Switch must come from the theme shape and should not be overridden.
- Margins and padding around a Switch should use the theme spacing scale instead of raw pixels.
- Text inside a Switch should use a Typography variant from the theme and must not set font sizes by hand.

## Example

```jsx
<Stack>
  <FormControlLabel
    control={<Switch defaultChecked />}
    label="Email notifications"
    labelPlacement="start"
  />
  <FormControlLabel control={<Switch />} label="Dark appearance" labelPlacement="start" />
</Stack>
```
