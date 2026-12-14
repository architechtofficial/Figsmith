# Card

## Purpose

Cards group a title, some content and optional actions into a single scannable unit.
They are the main building block of dashboards and overview screens.

## Variants

- `outlined`: the default surface on pages with a plain background.
- `elevation`: only for cards that can be picked up or that float above other content.
- CardHeader: title, subheader and one optional icon action.
- CardActions: the footer for the card's one or two actions.

## Rules

- A card must have a single subject; do not mix unrelated information in one card.
- Card titles should use the CardHeader title prop rather than a separate heading.
- Do not nest a card inside another card.
- Never put more than two buttons in CardActions; use text buttons there.
- Cards in the same row should have equal heights, which you get with Grid and height 100%.
- Card corners must come from the theme and should never be overridden with borderRadius.

## Properties

- `variant`: outlined, elevation

## Theme

- The Card must take its colours from the theme palette and never from hard-coded hex values.
- Corner radius on a Card must come from the theme shape and should not be overridden.
- Margins and padding around a Card should use the theme spacing scale instead of raw pixels.
- Text inside a Card should use a Typography variant from the theme and must not set font sizes by hand.

## Example

```jsx
<Card variant="outlined">
  <CardHeader title="Open orders" subheader="Last 7 days" />
  <CardContent>
    <Typography variant="h5">128</Typography>
    <Typography variant="body2" sx={{ color: 'text.secondary' }}>
      14 more than last week
    </Typography>
  </CardContent>
  <CardActions>
    <Button size="small">View orders</Button>
  </CardActions>
</Card>
```
