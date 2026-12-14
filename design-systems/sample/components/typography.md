# Typography

## Purpose

Typography applies the type scale so that text looks the same on every screen.
This design system uses a small subset of the scale: h1 and h2 are never used inside screens.

## Variants

- `h5`: the page title, used once per screen.
- `h6`: section titles inside a page or card.
- `body1`: normal paragraphs and the main text of lists.
- `body2`: secondary text, table cells and descriptions.
- `caption`: timestamps, helper notes and legal text.

## Rules

- Each screen must have exactly one page title and it must use the h5 variant.
- Do not use the h1 or h2 variants anywhere on a screen.
- Section titles should use h6 and must follow the page title in a logical order.
- Use color="text.secondary" for supporting text instead of lightening colours by hand.
- Never set fontSize, fontWeight or fontFamily by hand; choose the variant that fits.
- Avoid centring paragraphs of text; centred text is only for short empty-state messages.
- Use the component prop when the semantic element differs from the visual style.

## Properties

- `variant`: h3, h4, h5, h6, subtitle1, subtitle2, body1, body2, caption, overline
- `color`: text.primary, text.secondary, primary, error
- `align`: left, center, right

## Theme

- The Typography must take its colours from the theme palette and never from hard-coded hex values.
- Corner radius on a Typography must come from the theme shape and should not be overridden.
- Margins and padding around a Typography should use the theme spacing scale instead of raw pixels.
- Text inside a Typography should use a Typography variant from the theme and must not set font sizes by hand.

## Example

```jsx
<Stack spacing={1}>
  <Typography variant="h5">Orders</Typography>
  <Typography variant="body2" sx={{ color: 'text.secondary' }}>
    Review, filter and export recent orders.
  </Typography>
  <Typography variant="h6" sx={{ pt: 2 }}>Needs attention</Typography>
  <Typography variant="caption" sx={{ color: 'text.secondary' }}>
    Updated 5 minutes ago
  </Typography>
</Stack>
```
