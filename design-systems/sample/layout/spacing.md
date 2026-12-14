# Spacing

## Overview

All distances come from one 8 pixel scale provided by the theme. Using the scale keeps screens rhythmic and lets the whole product tighten or loosen by changing a single value.

## Scale

- 1 = 8px: related items, such as an icon and its label.
- 2 = 16px: fields in a form and items in a row.
- 3 = 24px: sections on a page and card padding.
- 4 = 32px: major page regions.

## Rules

- Margins and padding must use the theme spacing scale, for example `sx={{ p: 3 }}`.
- Never write raw pixel values for margins or paddings.
- Use Stack with spacing to separate siblings instead of adding margin to each child.
- Spacing between form fields should be 2 and spacing between sections should be 3.
- Do not combine Stack spacing with margins on the same children.
- Avoid half steps such as 0.5 except inside dense components like chips.
- Card and Paper padding should be 3 for content and 2 for compact panels.

## Example

```jsx
<Stack spacing={3}>
  <Typography variant="h5">Settings</Typography>
  <Paper variant="outlined" sx={{ p: 3 }}>
    <Stack spacing={2}>
      <TextField label="Display name" defaultValue="Maya Lindqvist" />
      <TextField label="Email" defaultValue="maya@example.com" />
    </Stack>
  </Paper>
</Stack>
```
