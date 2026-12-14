Write the screen into `screen.jsx`. Your working folder is already this
screen's folder, so create the file directly there with the `create` tool and
pass only the file name, not a path.

**Do not describe the screen, write it.** Dumping a component list or a layout
description into the chat is not producing anything; the job is not done until
`screen.jsx` exists. After writing, open the file with `view` and check that the
content is complete.

Use only the file tools: `view` to read, `create` to write a new file, `edit`
to change part of an existing one. The shell and the internet are closed in
this environment; a command or a web request is refused and only wastes a turn.

**If a change to an existing screen is requested**, the file is already in the
folder: `view` it first, then use `edit` to change only the lines concerned.
Copy the piece to be replaced exactly from what `view` showed; it must appear
once in the file, so add a few surrounding lines if it is not unique. Rewriting
the whole file for a one-line change is slow and risks changing parts you did
not mean to touch.
