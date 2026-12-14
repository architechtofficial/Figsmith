Write the screen into `screen.jsx` with the `write_file` tool. The tool writes
into the folder you were given; pass only the file name, not a path.

**Do not describe the screen, write it.** Dumping a component list or a layout
description into the chat is not producing anything; the job is not done until
`write_file` has been called. After writing, read the file back with
`read_file` and check that the content is complete.

**If a change to an existing screen is requested**, use `edit_file`, not
`write_file`: copy the piece to be changed exactly from the `read_file` output
and give its replacement. The piece must appear once in the file; if the tool
finds more than one match, add a few surrounding lines to make it unique.
Rewriting the whole file for a one-line change is slow and risks changing
parts you did not mean to touch.
