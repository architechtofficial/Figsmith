# Button

## Purpose

Buttons let people start an action such as saving a form, creating a record or confirming a dialog.
Every screen should make the most important action obvious by giving it exactly one filled button.

## Variants

- `contained`: the single primary action on a screen or in a dialog.
- `outlined`: a secondary action that sits beside the primary one, such as Cancel or Back.
- `text`: low-emphasis actions inside cards, tables and dialog footers.
- `color="error"`: destructive actions only, for example deleting a project.

## Rules

- A screen must contain at most one contained button in the same visual group.
- Button labels must be short verbs or verb phrases such as Save changes or Add member.
- Do not set a button colour to warning or info because this design system does not allow them.
- Never write button labels in uppercase because the theme already disables text transformation.
- Always use the error colour for destructive actions and confirm them in a dialog.
- Icons inside a button should use the startIcon prop and only use Material Symbols Rounded.
- Disabled buttons must still keep a readable label so people understand what is unavailable.
- Avoid using a button for navigation; use a Link when the action only changes the page.

## Properties

- `variant`: contained, outlined, text
- `size`: small, medium, large
- `color`: primary, secondary, error, inherit
- `disabled`: true or false

## Theme

- The Button must take its colours from the theme palette and never from hard-coded hex values.
- Corner radius on a Button must come from the theme shape and should not be overridden.
- Margins and padding around a Button should use the theme spacing scale instead of raw pixels.
- Text inside a Button should use a Typography variant from the theme and must not set font sizes by hand.

## Example

```jsx
<Stack direction="row" spacing={2}>
  <Button variant="outlined" color="inherit">Cancel</Button>
  <Button
    variant="contained"
    startIcon={<span className="material-symbols-rounded">save</span>}
  >
    Save changes
  </Button>
  <Button variant="text" color="error">Delete project</Button>
</Stack>
```
