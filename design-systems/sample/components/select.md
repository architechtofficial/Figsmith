# Select

## Purpose

Selects let people pick one option from a known list when there are roughly five to fifteen choices.
They are composed of a FormControl, an InputLabel, the Select itself and one MenuItem per option.

## Variants

- `outlined`: the default for forms, matching TextField.
- `size="small"`: filter bars and table toolbars.
- Use RadioGroup instead when there are fewer than five options and all should be visible.
- Use a searchable input instead when the list grows beyond fifteen items.

## Rules

- Every select must be wrapped in a FormControl with an InputLabel that matches its label prop.
- Options must be sorted in a predictable order such as alphabetical or by frequency.
- Do not use a select for yes or no choices; use a Switch or a Checkbox.
- Avoid empty placeholder menu items; set a sensible default value instead.
- Option labels should stay short enough to fit on one line.
- A select must use the same size and variant as the text fields around it.

## Properties

- `variant`: outlined, filled
- `size`: small, medium
- `fullWidth`: true or false

## Theme

- The Select must take its colours from the theme palette and never from hard-coded hex values.
- Corner radius on a Select must come from the theme shape and should not be overridden.
- Margins and padding around a Select should use the theme spacing scale instead of raw pixels.
- Text inside a Select should use a Typography variant from the theme and must not set font sizes by hand.

## Example

```jsx
<FormControl fullWidth>
  <InputLabel id="status-label">Status</InputLabel>
  <Select labelId="status-label" label="Status" defaultValue="active">
    <MenuItem value="active">Active</MenuItem>
    <MenuItem value="paused">Paused</MenuItem>
    <MenuItem value="archived">Archived</MenuItem>
  </Select>
</FormControl>
```
