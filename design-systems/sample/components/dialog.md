# Dialog

## Purpose

Dialogs interrupt the flow to confirm an action or to collect a few values.
They should be rare, short and always dismissible.

## Variants

- Confirmation: a title, one or two sentences and two buttons.
- Form dialog: a title and up to four fields, used for quick creation.
- `maxWidth="xs"`: confirmations.
- `maxWidth="sm"`: form dialogs.

## Rules

- A dialog must have a DialogTitle that names the decision or task.
- Dialog actions must be right-aligned with the primary action last.
- Destructive confirmations should name the item being deleted and use the error colour.
- Do not open a dialog from another dialog.
- Never use a dialog for long forms; give them their own screen instead.
- Always let people close a dialog with a Cancel button, the escape key and the backdrop.

## Properties

- `maxWidth`: xs, sm, md
- `fullWidth`: true or false

## Theme

- The Dialog must take its colours from the theme palette and never from hard-coded hex values.
- Corner radius on a Dialog must come from the theme shape and should not be overridden.
- Margins and padding around a Dialog should use the theme spacing scale instead of raw pixels.
- Text inside a Dialog should use a Typography variant from the theme and must not set font sizes by hand.

## Example

```jsx
<Dialog open maxWidth="xs" fullWidth>
  <DialogTitle>Delete project</DialogTitle>
  <DialogContent>
    <DialogContentText>
      Spring launch and its 12 tasks will be permanently removed.
    </DialogContentText>
  </DialogContent>
  <DialogActions>
    <Button color="inherit">Cancel</Button>
    <Button color="error" variant="contained">Delete</Button>
  </DialogActions>
</Dialog>
```
