# TextField

## Purpose

Text fields collect short pieces of free text such as names, emails and notes.
The label stays visible, which keeps forms understandable even after a value is typed.

## Variants

- `outlined`: the default for every form in the product.
- `filled`: only inside dense toolbars or filter bars where an outline feels heavy.
- `multiline`: notes and descriptions that may span several lines.
- `size="small"`: filters and inline editing; forms use the medium size.

## Rules

- Every text field must have a label; a placeholder alone is never enough.
- Text fields in a form should use fullWidth so that columns line up.
- Use helperText to explain format requirements before the person makes a mistake.
- Set error and helperText together so the message appears under the field that failed.
- Do not disable a field to hide it; remove it or show it as plain text instead.
- Required fields must use the required prop and should not rely on asterisks in the label text.
- Adornments should only hold a single icon or a short unit such as kg or EUR.

## Properties

- `variant`: outlined, filled
- `size`: small, medium
- `color`: primary, error
- `fullWidth`: true or false

## Theme

- The TextField must take its colours from the theme palette and never from hard-coded hex values.
- Corner radius on a TextField must come from the theme shape and should not be overridden.
- Margins and padding around a TextField should use the theme spacing scale instead of raw pixels.
- Text inside a TextField should use a Typography variant from the theme and must not set font sizes by hand.

## Example

```jsx
<Stack spacing={2}>
  <TextField label="Project name" defaultValue="Spring launch" fullWidth required />
  <TextField
    label="Owner email"
    defaultValue="maya.lindqvist@example.com"
    helperText="We send status updates to this address."
    fullWidth
  />
  <TextField label="Notes" multiline rows={3} fullWidth />
</Stack>
```
