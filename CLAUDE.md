# Overview

Dumont is a python library for prototyping MCP server, where tools and resources can be modified at run-time by editing source code. It can be used as both a library and as a command-line tool. Dumont will be developed with uv and distributed over github. 

# Specifications
## Development Tools
- implemented in python3.14 
- uses uv for packaging
## CLI
The CLI will be implemented with the foillowing interface:
'''dumont <servername>'''
Where <servername> serves as both the name of the MCP server and the name of folder containing source code.

WIthin the folder, any python file will be scanned for functions that do not start with an underscore. Each function that passes the criteria will become a part of the mcp server. The dumont application will watch for file changes within <servername> to update or add tools. 

## Distribution
- Users will have to install dumont as either a tool or library from github using uv
- The readme should include install instructions using uv
