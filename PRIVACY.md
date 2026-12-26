# What Draftmaru reads, stores and sends

Draftmaru has no server of its own and no account. The project receives nothing about you, your files or your use.

## What it reads

In Figma, it reads the file name, the pages, the selection, and the layers, text, styles and images that a task needs. It also reads the ID and the name of your Figma account, and no other account data, such as your photo or email address. It does this only while its panel is open. On your computer, it reads the documents, code and folders that you or the AI host name. To confirm that you chose a design yourself, it reads the record of that conversation, which Codex keeps in `~/.codex/sessions` and Claude Code in `~/.claude/projects`. When you ask for a [first task](docs/guide.md#first-task), it reads what you wrote in the last chats about the present project, in the same app only. It also reads the names of recently changed files, the start script, and which web servers run in that project. Outside a project, it reads the names of the projects of recent chats. You can leave the chats out.

## What it stores

Everything stays on your computer. Workspaces, task records and settings are readable only for your user account.

| Place | Content |
|---|---|
| Your workspace folder | Plugin code, prepared tasks, results read from Figma, and [records of runs](docs/guide.md#metrics) |
| `import-page-out` in the folder where the command runs, or the folder that you choose | The text, the pictures and a screenshot of each [page that you import](docs/guide.md#import-page) |
| `~/.config/draftmaru` | Where your workspaces are, and settings |
| `~/.local/share/draftmaru` | The Python packages |
| `~/.local/state/draftmaru` | Copies of the plugin that updates need |

The panel also keeps small markers and settings in your Figma file and in the plugin storage of Figma. For each file in which you open the panel, the plugin storage holds the ID and the name of your Figma account, the file, the last page, and a plan and seat if you set them. This keeps the settings of two accounts apart. Deleting the folders in the table does not delete what is kept in Figma.

The panel sends the account ID, but not the name, and the names of the open file and page to the server on your own computer. The server keeps them in memory and does not write them to a file. The status pane in Claude Code shows the file and page names.

## What leaves your computer

| Connection | When | What is sent |
|---|---|---|
| Your AI host, Codex or Claude Code | You work in a chat | What the chat needs, including results read from Figma. The commands that show the open files or the profile also print the ID of your Figma account, and a plan and seat if you set them, but not your name. The terms and settings of that host apply. |
| Figma | You edit a file | The changes, as with any edit in Figma |
| GitHub | Installation, updates, and the startup check of an install from the original repository | A request for the public repository |
| PyPI, or your own mirror | Setup and updates | A request for public Python packages |
| `api.figma.com` | Only if you use the [asset library command](docs/asset-exchange.md) with your token | The file or component that you name |
| A website that you name | Only if a task imports the page, or takes media or observations from it | What a browser sends when it opens the page. It is a separate browser without your cookies and sign-ins. As in any browser, the page can load parts from other sites. |
| npm | Only if you turn on the optional browser connection | A request for a public package |
| [Metrics receivers](docs/guide.md#metrics), such as your own server or Slack | Only if you set one up | The records that you chose |

The panel in Figma talks only to the server on your own computer. That server accepts connections only from your computer.

If you offer a copy to others, check this page against your changes, and add your own contact.
