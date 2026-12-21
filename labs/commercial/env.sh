# labs/commercial/env.sh -- bash environment for the commercial-tool variants of the labs.
#
# Usage (on the department EDA server, tr220 lab machines):
#     source labs/commercial/env.sh
#
# License servers are NOT hard-coded here (this repository is public). They are taken from
#   1. variables you already exported (LM_LICENSE_FILE, SNPSLMD_LICENSE_FILE, CDS_LIC_FILE), or
#   2. the department-provided setup scripts in $ACD_SITE_SCRIPTS (default /opt/scripts),
#      which are csh/sh files; we translate their `setenv`/`export` lines for bash.
# Tool install roots can be overridden with the ACD_* variables below.

ACD_SITE_SCRIPTS=${ACD_SITE_SCRIPTS:-/opt/scripts}

_acd_import_lic() {  # _acd_import_lic <file> <VAR>: copy VAR=value from a csh or sh script
    local f=$1 v=$2 val
    [ -r "$f" ] || return 0
    val=$(sed -n -e "s/^[[:space:]]*setenv[[:space:]]\+$v[[:space:]]\+\([^[:space:]#]*\).*/\1/p" \
                 -e "s/^[[:space:]]*export[[:space:]]\+$v=\([^[:space:]#]*\).*/\1/p" "$f" | tail -1)
    [ -n "$val" ] && [ -z "${!v}" ] && export "$v=$val"
    return 0
}
_acd_import_lic "$ACD_SITE_SCRIPTS/sentaurus_setup.sh"   LM_LICENSE_FILE   # Synopsys server
_acd_import_lic "$ACD_SITE_SCRIPTS/setup_cadence_csh.sh" CDS_LIC_FILE      # Cadence server
_acd_import_lic "$ACD_SITE_SCRIPTS/setup_mentor_csh.sh"  MGLS_LICENSE_FILE # (not usually set)
if [ -z "$ACD_MENTOR_LIC" ] && [ -r "$ACD_SITE_SCRIPTS/setup_mentor_csh.sh" ]; then
    ACD_MENTOR_LIC=$(sed -n 's/^[[:space:]]*setenv[[:space:]]\+LM_LICENSE_FILE[[:space:]]\+\([^[:space:]#]*\).*/\1/p' \
                     "$ACD_SITE_SCRIPTS/setup_mentor_csh.sh" | tail -1)
fi
# Synopsys tools read SNPSLMD_LICENSE_FILE first, then LM_LICENSE_FILE.
export SNPSLMD_LICENSE_FILE=${SNPSLMD_LICENSE_FILE:-$LM_LICENSE_FILE}
# Mentor/Siemens tools share LM_LICENSE_FILE; append their server so one variable serves both vendors.
if [ -n "$ACD_MENTOR_LIC" ]; then
    case ":$LM_LICENSE_FILE:" in *":$ACD_MENTOR_LIC:"*) ;; *) export LM_LICENSE_FILE=${LM_LICENSE_FILE:+$LM_LICENSE_FILE:}$ACD_MENTOR_LIC;; esac
fi

# ---- install roots (as found on the tr220 lab machines, Dec 2026) ----
export ACD_SENTAURUS=${ACD_SENTAURUS:-/opt/synopsys/sentaurus/sentaurus/W-2024.09-SP1}
export ACD_HSPICE=${ACD_HSPICE:-/opt/synopsys/hspice/hspice/U-2023.03}
export VCS_HOME=${VCS_HOME:-/opt/synopsys/vcs/vcs/W-2024.09-SP2-1}
export ACD_DC=${ACD_DC:-/opt/synopsys/syn/U-2022.12-SP7-1}
export ACD_LC=${ACD_LC:-/opt/synopsys/slc/lc/W-2024.09-SP3}
export ACD_GENUS=${ACD_GENUS:-/opt/cadence/GENUS211}
export ACD_INNOVUS=${ACD_INNOVUS:-/opt/cadence/innovus211}
export ACD_XCELIUM=${ACD_XCELIUM:-/opt/cadence/XCELIUM2203}
export ACD_SPECTRE=${ACD_SPECTRE:-/opt/cadence/SPECTRE231}
export ACD_QUESTA=${ACD_QUESTA:-/opt/mentor/questa-2024/questasim}
export ACD_CALIBRE=${ACD_CALIBRE:-/opt/mentor/calibre_2024/aok_cal_2024.4_12.9}

for _d in "$ACD_SENTAURUS/bin" "$ACD_HSPICE/hspice/bin" "$VCS_HOME/bin" "$ACD_DC/bin" "$ACD_LC/bin" \
          "$ACD_GENUS/bin" "$ACD_INNOVUS/bin" "$ACD_XCELIUM/tools/bin" "$ACD_SPECTRE/tools/bin" \
          "$ACD_QUESTA/bin" "$ACD_CALIBRE/bin"; do
    [ -d "$_d" ] && case ":$PATH:" in *":$_d:"*) ;; *) PATH=$PATH:$_d;; esac
done
export PATH
unset _d
export MGC_HOME=${MGC_HOME:-$ACD_CALIBRE}
export CALIBRE_HOME=${CALIBRE_HOME:-$ACD_CALIBRE}
