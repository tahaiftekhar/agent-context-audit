"""Pure analysis code.

Nothing in this package talks to a database or the network. It receives a
`RepoSource` (something that can list a repository's files and read one of
them) and returns plain data. That keeps the rules testable with fixtures.
"""
