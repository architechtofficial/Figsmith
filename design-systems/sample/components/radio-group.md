# RadioGroup

## Purpose

Radio groups make a single choice among a small set of options visible at a glance.
Each option is a Radio inside a FormControlLabel, and the group shares one name and value.

## Variants

- Vertical list: the default, easiest to scan.
- `row`: two or three very short options such as Monthly and Yearly.
- Use a Select instead when there are more than five options.

## Rules

- Radio groups must have exactly one option selected by default.
- Every radio must be wrapped in a FormControlLabel so the label is clickable.
- A radio group should have a FormLabel that names the question being answered.
- Do not use radio buttons for options that can be combined; use checkboxes instead.
- Avoid more than five radio options in one group.
- Options should be ordered logically, for example from smallest to largest.

## Properties

- `row`: true or false
- `color`: primary, secondary

## Theme

- The RadioGroup must take its colours from the theme palette and never from hard-coded hex values.
- Corner radius on a RadioGroup must come from the theme shape and should not be overridden.
- Margins and padding around a RadioGroup should use the theme spacing scale instead of raw pixels.
- Text inside a RadioGroup should use a Typography variant from the theme and must not set font sizes by hand.

## Example

```jsx
<FormControl>
  <FormLabel id="plan-label">Billing period</FormLabel>
  <RadioGroup aria-labelledby="plan-label" defaultValue="monthly" name="plan">
    <FormControlLabel value="monthly" control={<Radio />} label="Monthly" />
    <FormControlLabel value="yearly" control={<Radio />} label="Yearly" />
  </RadioGroup>
</FormControl>
```
