# Tabs

## Purpose

Tabs organise sibling views of one subject, such as Overview, Activity and Settings of a project.
Only one panel is visible at a time and the selected tab stays highlighted.

## Variants

- `standard`: two to five short tabs that fit the width.
- `scrollable`: more than five tabs or narrow screens.
- `fullWidth`: a two or three tab switch inside a card or dialog.
- `orientation="vertical"`: only in side panels.

## Rules

- Tabs must switch content on the same page and must not navigate to a different screen.
- Tab labels should be one or two words and must not contain icons alone.
- Do not nest tabs inside tabs.
- The first tab should always be selected when the page opens.
- Never hide required form fields behind an inactive tab.
- Always link each Tab to its panel with matching ids for assistive technology.

## Properties

- `variant`: standard, scrollable, fullWidth
- `orientation`: horizontal, vertical
- `textColor`: primary, secondary, inherit

## Theme

- The Tabs must take its colours from the theme palette and never from hard-coded hex values.
- Corner radius on a Tabs must come from the theme shape and should not be overridden.
- Margins and padding around a Tabs should use the theme spacing scale instead of raw pixels.
- Text inside a Tabs should use a Typography variant from the theme and must not set font sizes by hand.

## Example

```jsx
<Box>
  <Tabs value={0} aria-label="Project sections">
    <Tab label="Overview" />
    <Tab label="Activity" />
    <Tab label="Settings" />
  </Tabs>
  <Box sx={{ pt: 2 }}>
    <Typography variant="body1">Spring launch is on track for May 12.</Typography>
  </Box>
</Box>
```
