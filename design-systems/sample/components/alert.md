# Alert

## Purpose

Alerts communicate something that needs attention: a result, a warning or a problem.
They stay in the page flow, close to the content they are about.

## Variants

- `severity="info"`: neutral news such as a scheduled maintenance window.
- `severity="success"`: a completed action that people should know succeeded.
- `severity="warning"`: something may go wrong if people proceed.
- `severity="error"`: something failed and must be fixed.

## Rules

- Alerts must state what happened and, if possible, what to do next.
- Use AlertTitle only when the message needs a heading and more than one sentence.
- Do not stack more than two alerts on one screen.
- Alerts should use the standard variant unless the page background makes it hard to read.
- Never use an alert for marketing messages or decorative content.
- Always place page-level alerts directly under the page title.

## Properties

- `severity`: success, info, warning, error
- `variant`: standard, outlined, filled

## Theme

- The Alert must take its colours from the theme palette and never from hard-coded hex values.
- Corner radius on an Alert must come from the theme shape and should not be overridden.
- Margins and padding around an Alert should use the theme spacing scale instead of raw pixels.
- Text inside an Alert should use a Typography variant from the theme and must not set font sizes by hand.

## Example

```jsx
<Alert severity="warning" action={<Button color="inherit" size="small">Review</Button>}>
  <AlertTitle>Payment method expires soon</AlertTitle>
  The card ending in 4242 expires next month.
</Alert>
```
