syntax on
set background=light

function! ClearRegisters()
    let regs='abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789/-="*+'
    let i=0
    while (i<strlen(regs))
        exec 'let @'.regs[i].'=""'
        let i=i+1
    endwhile
endfunction

command! ClearRegisters call ClearRegisters()

if has('macunix')
    execute 'source' fnameescape(fnamemodify(resolve(expand('<sfile>:p')), ':h:h') . '/macos/fzf.vim')
endif
