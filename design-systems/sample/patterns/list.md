# List pattern

## When to use

Use this pattern when people browse, search and act on many records of the same kind, such as orders, projects or users.
Choose a Table for records with several comparable attributes and a List for simple records with one or two lines of text.

## Structure

From top to bottom:

1. Page title (h5) with the primary action aligned to the end of the same row.
2. A filter row with a search field and up to three select filters.
3. The table or list inside an outlined Paper.
4. Pagination below the table.

## Rules

- A list screen must have one primary action, such as Add order, placed beside the page title.
- Search and filters should sit directly above the data and use the small size.
- Tables must use TableContainer and should show at most six columns.
- Status values must be shown as small Chips with a consistent colour per status.
- Row actions should be icon buttons in the last column and must have an aria-label.
- Always show pagination when the data can exceed ten rows.
- Never show an empty list without a message that explains how to add the first record.
- The list must open filled with at least five realistic sample rows.

## Example

```jsx
<Container maxWidth="lg">
  <Stack spacing={3}>
    <Stack direction="row" sx={{ justifyContent: 'space-between', alignItems: 'center' }}>
      <Typography variant="h5">Orders</Typography>
      <Button
        variant="contained"
        startIcon={<span className="material-symbols-rounded">add</span>}
      >
        Add order
      </Button>
    </Stack>
    <Stack direction="row" spacing={2}>
      <TextField size="small" label="Search orders" />
      <FormControl size="small" sx={{ minWidth: 160 }}>
        <InputLabel id="status-label">Status</InputLabel>
        <Select labelId="status-label" label="Status" defaultValue="all">
          <MenuItem value="all">All</MenuItem>
          <MenuItem value="paid">Paid</MenuItem>
        </Select>
      </FormControl>
    </Stack>
    <TableContainer component={Paper} variant="outlined">
      <Table>
        <TableHead>
          <TableRow>
            <TableCell>Order</TableCell>
            <TableCell>Customer</TableCell>
            <TableCell>Status</TableCell>
            <TableCell align="right">Total</TableCell>
          </TableRow>
        </TableHead>
        <TableBody>
          <TableRow>
            <TableCell>#1042</TableCell>
            <TableCell>Maya Lindqvist</TableCell>
            <TableCell><Chip label="Paid" color="success" size="small" /></TableCell>
            <TableCell align="right">EUR 218.00</TableCell>
          </TableRow>
        </TableBody>
      </Table>
      <TablePagination component="div" count={42} page={0} rowsPerPage={10} onPageChange={() => {}} />
    </TableContainer>
  </Stack>
</Container>
```
