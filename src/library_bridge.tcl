if {[catch {
    load [file join $env(CDSROOT) tools capture orDb_Dll_Tcl.dll] DboTclWriteBasic
    foreach {operation input output} $argv {
        switch -- $operation {
            append {set state [XMATIC_XML2OLB $input $output 1]}
            create {set state [XMATIC_XML2OLB $input $output 0]}
            inspect {set state [XMATIC_OLB2XML $input $output]}
            read_design {set state [XMATIC_DSN2XML $input $output]}
            default {error "Unknown library operation"}
        }
        if {[$state Failed] || ![file exists $output]} {error "$operation failed"}
    }
} message]} {puts stderr $message; exit 1}
