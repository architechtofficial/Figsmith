# Avatar

## Purpose

Avatars help people recognise who owns, wrote or is assigned to something.
When no photo is available they fall back to initials.

## Variants

- `circular`: people.
- `rounded`: teams, projects and organisations.
- Initials: two letters taken from the first and last name.
- Icon: a generic placeholder when the name is not known.

## Rules

- An avatar must show two initials when no image is available.
- Do not use real photographs of real people in sample data.
- Avatars should be paired with a name, either beside or next to them.
- Use the theme palette for avatar backgrounds and never a hand-picked colour.
- Never place text other than initials inside an avatar.
- Always keep avatar sizes consistent within the same list.

## Properties

- `variant`: circular, rounded, square

## Theme

- The Avatar must take its colours from the theme palette and never from hard-coded hex values.
- Corner radius on an Avatar must come from the theme shape and should not be overridden.
- Margins and padding around an Avatar should use the theme spacing scale instead of raw pixels.
- Text inside an Avatar should use a Typography variant from the theme and must not set font sizes by hand.

## Example

```jsx
<Stack direction="row" spacing={1.5} sx={{ alignItems: 'center' }}>
  <Avatar sx={{ bgcolor: 'primary.main' }}>ML</Avatar>
  <Box>
    <Typography variant="body1">Maya Lindqvist</Typography>
    <Typography variant="caption" sx={{ color: 'text.secondary' }}>Project owner</Typography>
  </Box>
</Stack>
```
