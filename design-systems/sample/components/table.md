# Table

## Purpose

Tables show many records with the same attributes so people can scan, compare and act on them.
Use them for data, never to lay out a page.

## Variants

- `size="medium"`: the default for lists with a few columns.
- `size="small"`: dense data with many columns.
- `stickyHeader`: long tables that scroll inside a fixed height.
- TablePagination: any table that can exceed ten rows.

## Rules

- A table must be wrapped in a TableContainer so it can scroll horizontally on narrow screens.
- Column headers must be short nouns and should describe the data below them.
- Numeric columns must be right-aligned and text columns left-aligned.
- Do not put more than six columns in a table; move detail into a side panel.
- Row actions should be icon buttons in the last column, no more than two per row.
- Always show TablePagination when a table can have more than ten rows.
- Never show an empty table; show a message that explains how to add the first record.

## Properties

- `size`: small, medium
- `stickyHeader`: true or false

## Theme

- The Table must take its colours from the theme palette and never from hard-coded hex values.
- Corner radius on a Table must come from the theme shape and should not be overridden.
- Margins and padding around a Table should use the theme spacing scale instead of raw pixels.
- Text inside a Table should use a Typography variant from the theme and must not set font sizes by hand.

## Example

```jsx
<TableContainer component={Paper} variant="outlined">
  <Table size="small">
    <TableHead>
      <TableRow>
        <TableCell>Order</TableCell>
        <TableCell>Customer</TableCell>
        <TableCell align="right">Total</TableCell>
      </TableRow>
    </TableHead>
    <TableBody>
      <TableRow>
        <TableCell>#1042</TableCell>
        <TableCell>Maya Lindqvist</TableCell>
        <TableCell align="right">EUR 218.00</TableCell>
      </TableRow>
    </TableBody>
  </Table>
  <TablePagination component="div" count={42} page={0} rowsPerPage={10} onPageChange={() => {}} />
</TableContainer>
```
