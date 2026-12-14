# Form pattern

## When to use

Use this pattern when people create or edit a single record, such as a new project, a customer or an account setting.
It fits any screen whose main job is collecting values and saving them with one action.

## Structure

From top to bottom:

1. Page title (h5) and one line of supporting text.
2. An optional page-level Alert for errors that affect the whole form.
3. Groups of fields, each with an h6 section title.
4. A button row with Cancel on the left of Save changes, aligned to the end.

## Rules

- A form screen must be a single column no wider than 800 pixels, centred on the page.
- Fields in a group should be stacked vertically with theme spacing of 2.
- Related short fields such as first name and last name may share a row using Grid.
- Every field must have a visible label and should explain strict formats with helper text.
- The form must have exactly one contained button, labelled with a verb, at the end of the form.
- Validation errors must appear under the field that failed and must say how to fix it.
- Do not disable the save button to signal errors; show the errors instead.
- Always start the form filled with realistic sample values so that the layout is visible.

## Example

```jsx
<Box sx={{ maxWidth: 800, mx: 'auto' }}>
  <Stack spacing={3}>
    <Box>
      <Typography variant="h5">New project</Typography>
      <Typography variant="body2" sx={{ color: 'text.secondary' }}>
        Projects group tasks, files and people.
      </Typography>
    </Box>
    <Paper variant="outlined" sx={{ p: 3 }}>
      <Stack spacing={2}>
        <Typography variant="h6">Details</Typography>
        <TextField label="Project name" defaultValue="Spring launch" fullWidth required />
        <FormControl fullWidth>
          <InputLabel id="owner-label">Owner</InputLabel>
          <Select labelId="owner-label" label="Owner" defaultValue="maya">
            <MenuItem value="maya">Maya Lindqvist</MenuItem>
            <MenuItem value="jonas">Jonas Weber</MenuItem>
          </Select>
        </FormControl>
        <FormControlLabel control={<Switch defaultChecked />} label="Notify team members" />
      </Stack>
    </Paper>
    <Stack direction="row" spacing={2} sx={{ justifyContent: 'flex-end' }}>
      <Button variant="outlined" color="inherit">Cancel</Button>
      <Button variant="contained">Create project</Button>
    </Stack>
  </Stack>
</Box>
```
