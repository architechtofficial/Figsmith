---
name: design-system-core
description: >-
  Always-loaded core rules of the Sample Design System: which components to use,
  how to style them with the theme, how to write icons and sample data, and how
  to report the result. Read this before building any screen.
---

# Sample Design System: core rules

These rules apply to every screen, whatever it shows. The component, pattern, layout
and token documents add detail; this file is the part that is never skipped.

## Components

- Screens must use only components listed in the contract, plus the layout primitives Box, Stack, Grid, Container and Paper.
- Always read the component document before using a component, and follow its variants and rules.
- Do not invent props or values that the contract does not list for a component.
- Never import anything; MUI components are available by name and icons come from the helper below.

## Icons

- Icons must come from Material Symbols Rounded and nowhere else.
- Write an icon as `<SymbolIcon name="search" />` or as `<span className="material-symbols-rounded">search</span>`.
- Use only icon names that exist in the Material Symbols list.
- Icon-only buttons must have an aria-label.

## Colour, type and spacing

- Colours must come from the theme palette, for example `color="primary"` or `sx={{ color: 'text.secondary' }}`, and never from hex values.
- Spacing must use the theme scale (`p: 3`, `spacing={2}`) and never raw pixel values.
- Corner radius must come from the theme; do not set borderRadius by hand.
- The page title uses the h5 variant, section titles use h6, and h1 or h2 are never used.
- Single-column screens should be centred with `<Box sx={{ maxWidth: 800, mx: 'auto' }}>`.
- Wide screens should use `<Container maxWidth="lg">` and the 12-column Grid.

## Sample data

- Sample data must be realistic but obviously fictional; never use real people or real companies.
- Email addresses must use the example.com domain, such as name@example.com.
- Never use placeholder text such as lorem ipsum; write real sentences.
- Every screen must start filled with sample data so that the layout is visible immediately.
- Use neutral product themes such as orders, projects, users and settings.

## Behaviour

- Each screen should have one clear primary action, shown as the only contained button.
- Do not leave dead ends: empty states must explain what to do next.
- Forms must validate on submit and show messages under the failing field.

## Report

- Finish every task with a short written report.
- The report must end with a `## Components Used` section listing each component that appears on the screen.
- The report must then include an `## Open Questions` section for anything unclear or assumed, or the word None.
- Never claim a rule was followed without checking it against the screen.
