# Grid

## Overview

Screens are laid out on a 12-column grid. The grid keeps content aligned and lets a screen adapt from phones to wide desktops.

## Rules

- Wrap multi-column screens in a Container with maxWidth "lg" so content never stretches across wide monitors.
- Single-column screens such as forms must be centred with `<Box sx={{ maxWidth: 800, mx: 'auto' }}>`.
- Side-panel layouts must use Grid with md={8} for the main area and md={4} for the side panel.
- Every Grid item should declare xs={12} so that columns stack on narrow screens.
- Use Grid container spacing={2} between columns and do not add extra margins to grid items.
- Do not nest grids more than two levels deep.
- Never fix a column width in pixels; let the grid divide the space.

## Example

```jsx
<Container maxWidth="lg">
  <Grid container spacing={2}>
    <Grid item xs={12} md={8}>
      <Paper variant="outlined" sx={{ p: 3 }}>Main content</Paper>
    </Grid>
    <Grid item xs={12} md={4}>
      <Paper variant="outlined" sx={{ p: 3 }}>Side panel</Paper>
    </Grid>
  </Grid>
</Container>
```
