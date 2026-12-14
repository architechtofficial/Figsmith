# Dashboard pattern

## When to use

Use this pattern for overview screens that summarise the state of a workspace with a few key numbers and recent activity.
A dashboard answers "how are things going?" at a glance and links to the detailed screens.

## Structure

From top to bottom:

1. Page title (h5) and the date range or workspace name as supporting text.
2. A row of three or four summary cards, each with one number.
3. A main area with a wider card (Grid md=8) and a narrower card (Grid md=4).
4. A short list of recent activity.

## Rules

- A dashboard must use the 12-column Grid inside a Container with maxWidth lg.
- Summary cards should show one number, one label and one short comparison line.
- Do not put more than four summary cards in one row.
- Cards in the same row must have equal height.
- Every card should link to the screen that holds the full data.
- Never use more than two chart or visual types on one dashboard.
- Always fill every card with realistic sample numbers so that the layout is visible.

## Example

```jsx
<Container maxWidth="lg">
  <Stack spacing={3}>
    <Typography variant="h5">Overview</Typography>
    <Grid container spacing={2}>
      <Grid item xs={12} sm={6} md={3}>
        <Card variant="outlined" sx={{ height: '100%' }}>
          <CardContent>
            <Typography variant="body2" sx={{ color: 'text.secondary' }}>Open orders</Typography>
            <Typography variant="h5">128</Typography>
          </CardContent>
        </Card>
      </Grid>
      <Grid item xs={12} sm={6} md={3}>
        <Card variant="outlined" sx={{ height: '100%' }}>
          <CardContent>
            <Typography variant="body2" sx={{ color: 'text.secondary' }}>Active projects</Typography>
            <Typography variant="h5">14</Typography>
          </CardContent>
        </Card>
      </Grid>
    </Grid>
    <Grid container spacing={2}>
      <Grid item xs={12} md={8}>
        <Card variant="outlined" sx={{ height: '100%' }}>
          <CardHeader title="Recent activity" />
          <CardContent>
            <Typography variant="body2">Maya Lindqvist closed order #1042.</Typography>
          </CardContent>
        </Card>
      </Grid>
      <Grid item xs={12} md={4}>
        <Card variant="outlined" sx={{ height: '100%' }}>
          <CardHeader title="Team" />
          <CardContent>
            <Avatar>ML</Avatar>
          </CardContent>
        </Card>
      </Grid>
    </Grid>
  </Stack>
</Container>
```
