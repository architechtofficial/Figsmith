# Checkbox

## Purpose

Checkboxes let people turn independent options on or off, or select several rows from a list.
They are paired with a FormControlLabel so the label is part of the click target.

## Variants

- A single checkbox: one option that is confirmed on save, such as accepting terms.
- A group of checkboxes: several independent options where any combination is valid.
- `indeterminate`: the parent of a partly selected group, for example select all in a table.
- Use a Switch instead when the change takes effect immediately.

## Rules

- A checkbox must always be wrapped in a FormControlLabel so the label is clickable.
- Labels should describe the option in positive wording such as Send me weekly summaries.
- Do not use checkboxes for mutually exclusive choices; use a RadioGroup instead.
- Group related checkboxes in a FormGroup and give the group a FormLabel.
- Never pre-select a checkbox that records consent.
- Checkbox colour should stay primary unless the option is destructive, which uses error.

## Properties

- `color`: primary, secondary, error
- `size`: small, medium

## Theme

- The Checkbox must take its colours from the theme palette and never from hard-coded hex values.
- Corner radius on a Checkbox must come from the theme shape and should not be overridden.
- Margins and padding around a Checkbox should use the theme spacing scale instead of raw pixels.
- Text inside a Checkbox should use a Typography variant from the theme and must not set font sizes by hand.

## Example

```jsx
<FormGroup>
  <FormLabel>Notify me about</FormLabel>
  <FormControlLabel control={<Checkbox defaultChecked />} label="New comments" />
  <FormControlLabel control={<Checkbox />} label="Weekly summaries" />
  <FormControlLabel control={<Checkbox />} label="Billing reminders" />
</FormGroup>
```
