/^# Added by Antigravity CLI installer$/ {
  $!N
  /^# Added by Antigravity CLI installer\nexport PATH="(\$HOME|~|\/[^"]*)\/\.local\/bin:\$PATH"$/d
  P
  D
}
