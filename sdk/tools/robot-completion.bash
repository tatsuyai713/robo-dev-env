# Bash completion for the robot SDK. Only local, read-only list commands run.
# The values a setting accepts, from the last column of `ROBOT config` (one definition: robot_config.py).
_robot_sdk_choices() {
    "$1" config 2>/dev/null | sed -n "s/^. $2 .*(\(.*\))\$/\1/p" | tr -d "',"
}
_robot_sdk_complete() {
    local cmd=${COMP_WORDS[0]} robot=${COMP_WORDS[0]##*/} n=$COMP_CWORD
    local cur=${COMP_WORDS[n]-} prev=${COMP_WORDS[n-1]} action=${COMP_WORDS[1]-} op=${COMP_WORDS[2]-}
    local words='' groups='' key kind item
    COMPREPLY=()
    if (( n == 1 )); then
        words='project train sim live record config io demo select shell topic node --help'
        if [[ $robot == s1 ]]; then
            words+=' list id info help setup restore reboot poweroff devices usb connect disconnect
                calib bench lichtblick ros2 wifi-status speaker services policy
                uart hdvt-audit new build firmware session probe inventory photo
                snapshot deploy check run router zenoh exec observe test view stop'
        else
            words+=' bench bridge setup list id info version status services logs monitor wifi-status wifi-scan pad-status policies stock learn'
        fi
    elif [[ $action == live || $action == record ]]; then
        words='--sim'
        if [[ $action == record ]]; then words+=' --seconds --live'; fi
        if [[ $prev == --seconds ]]; then words=''
        elif (( n == 2 )); then
            if [[ $robot == s1 ]]; then words+=" $("$cmd" list --ids 2>/dev/null)"; else words+=" $("$cmd" list 2>/dev/null)"; fi
        fi
    elif [[ $robot == duck && $action == stock ]]; then
        if (( n == 2 )); then
            words='tasks list setup train export check play sim deploy reset push fake-robot --help'
        else
            case $prev in
                --task) words=$("$cmd" stock tasks 2>/dev/null | cut -d' ' -f1) ;;
                --slot) words='walk stand sitstand ground_pick kick_left kick_right roulade' ;;
                --device) words='gpu cpu' ;;
                --mouth) words='robot policy' ;;
                --onnx|--source) compopt -o filenames 2>/dev/null || :
                    mapfile -t COMPREPLY < <(compgen -f -- "$cur"); return 0 ;;
                --envs|--iterations|--seed|--checkpoint|--seconds|--vx|--save-every|--port) words='' ;;
                *)
                    case $op in
                        train) words='--task --envs --iterations --seed --resume --device --save-every --wandb --view' ;;
                        export) words='--checkpoint --mouth --device' ;;
                        play) words='--checkpoint --envs' ;;
                        sim) words='--slot --seconds --vx --onnx --live --no-live' ;;
                        deploy) words='--slot' ;;
                        reset) words='--slot' ;;
                        push) words='--check --docker --dry-run --source' ;;
                        fake-robot) words='--port --rebuild' ;;
                        setup) words='--rebuild' ;;
                    esac
                    if (( n == 3 )); then
                        case $op in
                            export|play|deploy) words+=" $("$cmd" stock list --names 2>/dev/null)" ;;
                            train) words+=" $("$cmd" stock list --names 2>/dev/null)" ;;
                            sim|check) words+=" $("$cmd" stock list --names --shipped 2>/dev/null)" ;;
                            reset|push) words+=" $("$cmd" list 2>/dev/null)" ;;
                            fake-robot) words='up down logs' ;;
                        esac
                    elif (( n == 4 )) && [[ $op == deploy ]]; then
                        words+=" $("$cmd" list 2>/dev/null)"
                    fi ;;
            esac
        fi
    elif [[ $robot == duck && $action == bridge ]]; then
        if (( n == 2 )); then
            words='deploy start stop restart status logs remove --help'
        elif [[ $prev == --lines || $prev == -n ]]; then
            words=''
        else
            words='--sim'
            case $op in
                logs) words+=' --lines' ;;
                deploy) words+=' --rebuild --remote-commands' ;;
            esac
            if [[ " ${COMP_WORDS[*]} " == *' --sim '* ]]; then
                words=${words/--sim/}
            elif (( n == 3 )); then
                words+=" $("$cmd" list 2>/dev/null)"
            fi
        fi
    elif [[ $robot == duck && $action == bench ]]; then
        # duck bench is for CMake apps of the earlier SDK only (io.yaml apps run next to duck_bridge)
        if (( n == 2 )); then groups=legacy-app; elif (( n == 3 )); then words="$("$cmd" list) --live"; else words=--live; fi
    elif [[ $robot == duck && $action == logs && $n == 2 ]]; then
        words='robotd btd configd updaterd padd mediad tofd bluetooth NetworkManager'
    elif [[ $robot == duck && $action =~ ^(setup|select|shell|info|status|services|version|logs|monitor|wifi-status|wifi-scan|pad-status|policies)$ ]]; then
        if (( n == 2 )) || [[ $action == logs && $n == 3 ]]; then words=$("$cmd" list 2>/dev/null); fi
        case $action in
            setup|select|shell|services) ;;
            logs) words+=' --lines --json' ;;
            monitor) words+=' --hz --json' ;;
            *) words+=' --json' ;;
        esac
    elif [[ ( $action == topic || $action == node ) && $n == 2 ]]; then
        words='list info'
        if [[ $action == topic ]]; then words+=' echo'; fi
    elif [[ $robot == s1 && ( $prev == --size || $prev == --camera-size ) ]]; then
        words='1280x720 640x360'
    elif [[ $robot == s1 && $action == project && ( $op == enable || $op == disable ) && $n == 4 ]]; then
        words='--now --sim'
    elif [[ $robot == s1 && ( $prev == --id ||
            ( $n == 2 && $action =~ ^(select|info|shell|reboot|poweroff|wifi-status|speaker)$ ) ||
            ( $n == 3 && $action == lichtblick && $op == real ) ) ]]; then
        if [[ $prev != --id ]]; then
            case $action in
                wifi-status) words='--watch --seconds' ;;
                lichtblick) words='--camera --camera-size --seconds --no-record --no-view' ;;
                speaker) words='play volume stop' ;;
            esac
        fi
        while read -r key; do
            if [[ -n $key && $key == "$cur"* ]]; then COMPREPLY+=("$key"); fi
        done < <("$cmd" list --ids 2>/dev/null)
    elif [[ $prev == --engine ]]; then
        words='mujoco isaac'
        if [[ $robot == duck && $action == train ]]; then words='mujoco surrogate isaac'; fi
        # io.yaml apps run only in robotd SIM (MuJoCo)
        if [[ $robot == duck && $action == sim ]] && "$cmd" project list --complete io-app 2>/dev/null | grep -qxF -- "$op"; then
            words='mujoco'
        fi
    elif [[ $prev == --device && ( $robot == s1 || $action == train ) ]]; then
        words=$(_robot_sdk_choices "$cmd" train.device)
    elif [[ $prev == --io || $prev == --output ]]; then
        compopt -o filenames 2>/dev/null || :
        mapfile -t COMPREPLY < <(compgen -f -- "$cur")
        return 0
    elif [[ $prev == --example ]]; then
        words='goal'
    elif [[ $prev == --from ]]; then
        if [[ " ${COMP_WORDS[*]} " != *' --training '* ]]; then
            words=$("$cmd" project list --complete from 2>/dev/null)  # trained training projects only
        else
            groups=training
        fi
    elif [[ $action == config ]]; then
        case $n in
            2) words='get set reset' ;;
            3) words='sim.engine sim.live train.engine train.seed train.parallel train.device'
               if [[ $robot == s1 ]]; then words+=' sim.camera train.physics_generations'; else words+=' sim.backend'; fi ;;
            4) if [[ $op == set ]]; then
                   case $prev in
                       train.engine) words=$(_robot_sdk_choices "$cmd" train.engine) ;;
                       *.engine) words='mujoco isaac' ;;
                       sim.live) words='true false' ;;
                       sim.camera) words='robot pinhole' ;;
                       sim.backend) words='robotd mujoco' ;;
                       train.device) words=$(_robot_sdk_choices "$cmd" train.device) ;;
                   esac
               fi ;;
        esac
    elif [[ $action == project ]]; then
        if (( n == 2 )); then
            words='new list info build'
            if [[ $robot == s1 ]]; then words+=' generate migrate deploy start stop restart status installed enable disable remove check logs export'; fi
            if [[ $robot == duck ]]; then words+=' generate migrate deploy check start stop restart status installed enable disable remove logs export'; fi
        elif (( n == 3 )); then
            case $op in
                installed) words='--sim' ;;
                info|generate) groups=all ;;
                list) words='--app --training' ;;
                build|deploy|check|start|stop|restart|status|enable|disable|remove|logs|migrate) groups=app ;;
                export) words=$("$cmd" project list --complete from 2>/dev/null) ;;  # trained only
            esac
        elif [[ $robot == duck && $op != new && $op != export ]]; then
            if [[ $op == build ]]; then words='--sim'
            elif [[ $op == migrate ]]; then words='--dry-run --replace'
            elif [[ $op == generate || $op == info ]]; then words=''
            else
                if [[ " ${COMP_WORDS[*]} " != *' --sim '* ]]; then
                    if (( n == 4 )); then words=$("$cmd" list); fi
                    words+=' --sim'
                fi
                case $op in
                    enable|disable) words+=' --now' ;;
                    deploy) [[ " ${COMP_WORDS[*]} " == *' --sim '* ]] || words+=' --remote-commands' ;;
                    logs) words+=' --lines' ;;
                esac
            fi
        else
            case $op in
                new) words='--training'
                     if [[ $robot == duck ]]; then
                         words+=' --from --example --cmake'
                         if [[ " ${COMP_WORDS[*]} " == *' --from '* ]]; then words='--io'; fi
                     fi
                     if [[ $robot == s1 ]]; then
                         words+=' --from --example'
                         if [[ " ${COMP_WORDS[*]} " == *' --from '* ]]; then
                             words=''
                             if [[ " ${COMP_WORDS[*]} " != *' --training '* ]]; then words='--io'; fi
                         fi
                     fi ;;
                start|stop|restart|status|remove|build|deploy|check) words='--sim' ;;
                logs) words='--sim --lines' ;;
                migrate) words='--dry-run --replace' ;;
                export) if (( n > 4 )); then words='--io'; fi ;;
            esac
        fi
    elif [[ $action == sim && $op == reset && $n == 3 ]]; then
        words='--dry-run'
    elif [[ $action == train || $action == sim ]]; then
        if [[ $action == sim && $n == 2 ]]; then words='reset'; fi
        if (( n == 2 )); then
            # only the names the command accepts: untrained training projects, apps and trained packages
            words+=" $("$cmd" project list --complete "$action" 2>/dev/null)"
        elif [[ $action == train ]]; then
            words='--engine --seed --parallel --device'
            if [[ $robot == s1 ]]; then words+=' --physics-generations'; else words+=' --io --legacy-package'; fi
        else
            words='--engine --live --no-live --x --y --seconds'
            if [[ $robot == duck ]]; then words+=' --until-reached'; fi
            if [[ $robot == duck ]] && ! "$cmd" project list --complete io-app 2>/dev/null | grep -qxF -- "$op"; then
                words='--engine --live --no-live'  # --x, --y and --seconds are for io.yaml apps
            fi
        fi
    elif [[ $robot == s1 ]]; then
        case $action in
            help) words='--all project train sim config select info list id shell' ;;
            list) words='--usb' ;;
            usb) words='auto' ;;
            calib)
                if (( n == 2 )); then
                    words='board start status save check on off'
                else
                    case $op in
                        board) words='--output' ;;
                        start) words='--id --size --new --headless' ;;
                        save) words='--id --size --square-mm --replace' ;;
                        check|status|on|off) words='--id --size' ;;
                    esac
                fi ;;
            lichtblick)
                if (( n == 2 )); then words='prepare sim real view record test'
                else words='--seconds --no-view --no-record'
                    if [[ $op == real ]]; then words+=' --camera --camera-size --vision --onboard-pattern'; fi
                fi ;;
            bench)
                if (( n == 2 )); then groups=sim
                else words='--raised --live --no-camera'; fi ;;
            wifi-status) words='--watch --seconds' ;;
            ros2) if (( n == 2 )); then words='build sim router samples check-samples smoke topic node service interface run launch ros2'; fi ;;
            policy) if (( n == 2 )); then words='train build sil run sim-build sim-deploy'; fi ;;
            firmware) if (( n == 2 )); then words='device directory'; fi ;;
            services) if (( n == 3 )); then words='status recover verify-boot'; fi ;;
            new|build)
                if (( n == 2 )); then
                    compopt -o filenames 2>/dev/null || :
                    mapfile -t COMPREPLY < <(compgen -d -- "$cur")
                elif [[ $action == build && $n == 3 ]]; then
                    words='arm64-v8a armeabi-v7a legacy lwrcl32 host'
                fi ;;
        esac
        case $prev in
            --camera) words='live' ;;
            --vision) words='bright' ;;
            --seconds|--square-mm|--onboard-pattern) words='' ;;
        esac
    fi
    if [[ -n $groups ]]; then
        while read -r key kind form; do
            [[ $key == "$cur"* ]] || continue
            case $groups in
                app) [[ $kind == app || $kind == inference ]] || continue ;;
                legacy-app) [[ $kind == app && -n $form ]] || continue ;;  # duck: "NAME app 以前の形式"
                sim) [[ $robot == duck || $kind != training ]] || continue ;;
                training)
                    if [[ $action == train ]]; then
                        [[ $kind == training || $kind == roundtrip ]] || continue
                    elif [[ " ${COMP_WORDS[*]} " == *' --training '* ]]; then
                        [[ $kind == roundtrip ]] || continue
                    else
                        [[ $kind == training ]] || continue
                    fi ;;
            esac
            COMPREPLY+=("$key")
        done < <("$cmd" project list 2>/dev/null)
    fi
    for item in $words; do
        [[ $item == "$cur"* ]] || continue
        if [[ $item == --* && " ${COMP_WORDS[*]} " == *" $item "* ]]; then continue; fi
        COMPREPLY+=("$item")
    done
    return 0
}
complete -F _robot_sdk_complete s1 duck

# Zenoh 1.10.1 corrupts payloads when only one side can open the other's shared memory, as with
# root and the desktop user. Root therefore stays a plain TCP client of the router.
if [[ $EUID == 0 && ${ZENOH_SESSION_CONFIG_URI:-} == /robo-dev-env/dev-env/config/zenoh-session.json5 ]]; then
    export ZENOH_SESSION_CONFIG_URI=/robo-dev-env/dev-env/config/session.json5
fi

# Resolve paired S1 endpoints on each invocation, including after setup/restore.
# Keep the desktop's SIM endpoint and leave explicitly sourced sessions alone.
if [[ -r /sdk/robot/s1/wifi/units.py && ${ZENOH_SESSION_CONFIG_URI:-} =~ ^/robo-dev-env/dev-env/config/(zenoh-)?session\.json5$ ]]; then
    unset ROS_DOMAIN_ID
    ros2() (
        if [[ ${ZENOH_SESSION_CONFIG_URI:-} =~ ^/robo-dev-env/dev-env/config/(zenoh-)?session\.json5$ &&
              -z ${ZENOH_CONFIG_OVERRIDE:-} && -z ${S1_ROS_PORT:-} ]]; then
            local peers mode=--watch
            if [[ ${2:-} == list || ${2:-} == info ]]; then mode=--snapshot; fi
            peers=$(python3 -B /sdk/robot/s1/wifi/units.py peers --sim --if-paired "$mode") || return 1
            if [[ -n $peers ]]; then
                unset ZENOH_SESSION_CONFIG_URI ZENOH_ROUTER
                export RMW_IMPLEMENTATION=rmw_zenoh_cpp ZENOH_ROUTER_CHECK_ATTEMPTS=-1
                export ZENOH_CONFIG_OVERRIDE="$peers"
            fi
            # A ROS daemon can retain a previous graph after the last S1 disappears.
            if [[ ${1:-} =~ ^(topic|node|service|action)$ && ${2:-} == list &&
                  " $* " != *" --no-daemon "* && " $* " != *" --spin-time"* ]]; then
                set -- "$@" --no-daemon --spin-time 0.75
            fi
        fi
        command ros2 "$@"
    )
fi
