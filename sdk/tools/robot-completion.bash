# Bash completion for the robot SDK. Only local, read-only list commands run.
# The values a setting accepts, from the last column of `ROBOT config` (one definition: robot_config.py).
_robot_sdk_choices() {
    "$1" config 2>/dev/null | sed -n "s/^. $2 .*(\(.*\))\$/\1/p" | tr -d "',"
}
_robot_sdk_complete() {
    local cmd=${COMP_WORDS[0]} robot=${COMP_WORDS[0]##*/} n=$COMP_CWORD
    local cur=${COMP_WORDS[n]-} prev=${COMP_WORDS[n-1]} action=${COMP_WORDS[1]-} op=${COMP_WORDS[2]-}
    local words='' groups='' key kind item
    local scene_options=''
    if (( n >= 2 )) && [[ $robot == s1 && ( $action == sim || $action == teleop ) ]]; then
        if [[ $prev == --world-file ]]; then
            compopt -o filenames 2>/dev/null || :
            mapfile -t COMPREPLY < <(compgen -f -- "$cur")
            return 0
        fi
        scene_options='--world --ball --ball-at --ball-color --world-file'
        for item in "${COMP_WORDS[@]:2:n-2}"; do
            case $item in
                --world-file|--world-file=*) scene_options=''; break ;;
                --world|--world=*|--ball*) scene_options='--world --ball --ball-at --ball-color' ;;
            esac
        done
    fi
    COMPREPLY=()
    if (( n == 1 )); then
        words='project train experiments demonstrate play verify review sim live record teleop config io demo select shell topic node --help'
        if [[ $robot == s1 ]]; then
            words+=' estop workflow results evaluate list id info help setup restore reboot poweroff devices usb connect disconnect
                calib bench lichtblick ros2 wifi-status speaker services policy
                uart hdvt-audit new build firmware session probe inventory photo
                snapshot deploy check run router zenoh exec observe test view stop'
        else
            words+=' workflow evaluate build deploy bench bridge setup list id info version status services logs monitor wifi-status wifi-scan pad-status policies stock learn'
        fi
    elif [[ $robot == s1 && $action == estop ]]; then
        if [[ $prev == --id ]]; then words=$("$cmd" list --ids 2>/dev/null); else words="stop status reset --id"; fi
    elif [[ $robot == s1 && ( $action == sim || $action == teleop ) && ( $prev == --world || $prev == --ball* ) ]]; then
        case $prev in
            --world) words='arena ball ball-panels ball-dark ball-court' ;;
            --ball) words='static circle line' ;;
            --ball-color) words='red green blue yellow magenta cyan' ;;
        esac
    elif [[ $action == teleop ]]; then
        words='--sim --start --live --record --yes --joy --level --repeat-delay --seconds'
        words+=" $scene_options"
        case $prev in
            --level|--repeat-delay|--seconds) words='' ;;
            *) if (( n == 2 )); then words+=" $("$cmd" list --ids 2>/dev/null)"; fi ;;
        esac
    elif [[ $action == live || $action == record ]]; then
        words='--sim'
        if [[ $action == record ]]; then words+=' --seconds --live'; fi
        if [[ $prev == --seconds ]]; then words=''
        elif (( n == 2 )); then
            words+=" $("$cmd" list --ids 2>/dev/null)"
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
                            reset|push) words+=" $("$cmd" list --ids 2>/dev/null)" ;;
                            fake-robot) words='up down logs' ;;
                        esac
                    elif (( n == 4 )) && [[ $op == deploy ]]; then
                        words+=" $("$cmd" list --ids 2>/dev/null)"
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
                words+=" $("$cmd" list --ids 2>/dev/null)"
            fi
        fi
    elif [[ $robot == duck && $action == bench ]]; then
        # duck bench is for CMake apps of the earlier SDK only (io.yaml apps run next to duck_bridge)
        if (( n == 2 )); then groups=legacy-app; elif (( n == 3 )); then words="$("$cmd" list --ids) --live"; else words=--live; fi
    elif [[ $robot == duck && $action == logs && $n == 2 ]]; then
        words='robotd btd configd updaterd padd mediad tofd bluetooth NetworkManager'
    elif [[ $robot == duck && $action =~ ^(setup|select|shell|info|status|services|version|logs|monitor|wifi-status|wifi-scan|pad-status|policies)$ ]]; then
        if (( n == 2 )) || [[ $action == logs && $n == 3 ]]; then words=$("$cmd" list --ids 2>/dev/null); fi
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
    elif [[ $action == experiments && $prev != --algorithm && $prev != --engine ]]; then
        words='--engine --algorithm --json --html'
    elif [[ $action == demonstrate ]]; then
        words='--samples --seed'
    elif [[ $action == workflow && $robot == duck && $prev != --algorithm && $prev != --engine && $prev != --model && $prev != --device ]]; then
        words='--algorithm --model --engine --parallel --iterations --device --seed --until --resume --dry-run --live --x --y --seconds --teacher'
        if [[ $prev == --until ]]; then words='train verify evaluate review'; fi
    elif [[ $prev == --model ]]; then
        words='compact wide'
    elif [[ $prev == --algorithm ]]; then
        words='ppo sac bc'
        if [[ $action == workflow ]]; then
            words+=' cem'
            if [[ $robot == duck ]]; then words+=' joints'; fi
        fi
    elif [[ $prev == --engine ]]; then
        words='mujoco isaac'
        if [[ $robot == s1 && ( $action == train || $action == evaluate ) ]]; then words+=' planar'; fi
        if [[ $robot == duck && $action == train ]]; then words='mujoco surrogate isaac'; fi
    elif [[ $prev == --device && ( $robot == s1 || $action == train ) ]]; then
        words=$(_robot_sdk_choices "$cmd" train.device)
    elif [[ $prev == --io || $prev == --output ]]; then
        compopt -o filenames 2>/dev/null || :
        mapfile -t COMPREPLY < <(compgen -f -- "$cur")
        return 0
    elif [[ $robot == s1 && $prev == --scenario ]]; then
        words='transfer extended'
    elif [[ $robot == duck && $action == sim && $prev == --stage ]]; then
        words='zero rise balance steps stride walk'
    elif [[ $prev == --example ]]; then
        words='goal ppo'
        if [[ $robot == duck ]]; then words+=' joints'; fi
    elif [[ $prev == --from ]]; then
        if [[ " ${COMP_WORDS[*]} " != *' --training '* ]]; then
            words=$("$cmd" project list --complete from 2>/dev/null)  # trained training projects only
        else
            groups=training
        fi
    elif [[ $prev == --backend && ( $action == build || $action == deploy || $action == project ) ]]; then words="zenoh native"
    elif [[ $action == config ]]; then
        case $n in
            2) words='get set reset' ;;
            3) words='lwrcl.backend sim.engine sim.live train.engine train.seed train.parallel train.device'
               if [[ $robot == s1 ]]; then words+=' sim.camera train.physics_generations'; else words+=' sim.backend'; fi ;;
            4) if [[ $op == set ]]; then
                   case $prev in
                       train.engine) words=$(_robot_sdk_choices "$cmd" train.engine) ;;
                       *.engine) words='mujoco isaac' ;;
                       sim.live) words='true false' ;;
                       sim.camera) words='robot pinhole' ;;
                       sim.backend) words='robotd mujoco' ;;
                       lwrcl.backend) words='zenoh native' ;;
                       train.device) words=$(_robot_sdk_choices "$cmd" train.device) ;;
                   esac
               fi ;;
        esac
    elif [[ $action == project ]]; then
        if (( n == 2 )); then
            words='new list info build delete'
            if [[ $robot == s1 ]]; then words+=' generate migrate deploy start stop restart status installed enable disable remove check logs export'; fi
            if [[ $robot == duck ]]; then words+=' generate migrate deploy check start stop restart status installed enable disable remove logs export'; fi
        elif (( n == 3 )); then
            case $op in
                installed) words='--sim' ;;
                info|generate|delete) groups=all ;;
                list) words='--app --training' ;;
                build|deploy|migrate) groups=app ;;
                check|start|stop|restart|status|enable|disable|remove|logs)
                    groups=app
                    if [[ $robot == s1 ]]; then words=all; fi ;;
                export) words=$("$cmd" project list --complete from 2>/dev/null) ;;  # trained only
            esac
        elif [[ $robot == duck && $op != new && $op != export ]]; then
            if [[ $op == build ]]; then words='--sim --backend'
            elif [[ $op == migrate ]]; then words='--dry-run --replace'
            elif [[ $op == generate || $op == info ]]; then words=''
            elif [[ $op == delete ]]; then words='--results'
            else
                if [[ " ${COMP_WORDS[*]} " != *' --sim '* ]]; then
                    if (( n == 4 )); then words=$("$cmd" list --ids); fi
                    words+=' --sim'
                fi
                case $op in
                    enable|disable) words+=' --now' ;;
                    deploy) words+=' --backend'; [[ " ${COMP_WORDS[*]} " == *' --sim '* ]] || words+=' --remote-commands' ;;
                    logs) words+=' --lines' ;;
                esac
            fi
        else
            case $op in
                new) words='--training --algorithm --model'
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
                build|deploy) words='--sim --backend' ;;
                start|stop|restart|status|remove|check) words='--sim' ;;
                logs) words='--sim --lines' ;;
                migrate) words='--dry-run --replace' ;;
                delete) words='--results' ;;
                export) if (( n > 4 )); then words='--io'; fi ;;
            esac
        fi
    elif [[ $action =~ ^(play|review|verify|deploy|build)$ || ( $robot == duck && $action == evaluate ) ]]; then
        if (( n == 2 )) || [[ $prev == --compare ]]; then
            words=$("$cmd" project list --complete from 2>/dev/null)
            if [[ $action == build && $robot == s1 ]]; then mapfile -t COMPREPLY < <(compgen -d -- "$cur"); fi
        else
            case $action in
                play|evaluate) words='--engine --live --no-live --x --y'
                     if [[ $robot == duck ]]; then words+=' --seconds'; fi ;;
                review) words='--json'
                     if [[ $robot == s1 ]]; then words+=' --compare'; fi ;;
                build|deploy) words='--sim --backend' ;;
                *) words='--sim' ;;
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
            words='--engine --seed --parallel --device --iterations'
            if [[ $robot == s1 ]]; then words+=' --physics-generations'; else words+=' --io --legacy-package'; fi
        else
            words='--engine --live --no-live --x --y --seconds'
            words+=" $scene_options"
            if [[ $robot == duck ]]; then words+=' --until-reached'; fi
            if [[ $robot == duck ]] && ! "$cmd" project list --complete io-app 2>/dev/null | grep -qxF -- "$op"; then
                words='--engine --live --no-live'
                if "$cmd" project list --complete joints 2>/dev/null | grep -qxF -- "$op"; then
                    words='--engine --stage --seconds --capture-camera'
                fi
            fi
        fi
    elif [[ $robot == s1 ]]; then
        case $action in
            workflow)
                case $prev in
                    --algorithm) words='ppo sac bc cem' ;;
                    --until) words='train evaluate export sim' ;;
                    *) words='--algorithm --teacher --model --engine --parallel --iterations --device --seed --until --resume --dry-run --min-success --live --x --y' ;;
                esac ;;
            results)
                if (( n == 2 )) || [[ $prev == --compare ]]; then words=$("$cmd" project list --complete from 2>/dev/null)
                else words='--json --compare'; fi ;;
            evaluate)
                if (( n == 2 )); then words=$("$cmd" project list --complete from 2>/dev/null)
                else words='--engine --episodes --seed --scenario'; fi ;;
            help) words='--all project train workflow play build deploy verify review results evaluate sim config select info list id shell' ;;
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

_robot_profile_complete() {
    local n=$COMP_CWORD cur=${COMP_WORDS[COMP_CWORD]} cmd=${COMP_WORDS[0]} words adapter item
    COMPREPLY=()
    if (( n == 1 )); then
        words="list $("$cmd" list --names 2>/dev/null)"
    elif (( n == 2 )); then
        words='describe signals project app workflow train experiments demonstrate sim play evaluate review build native-test relay-build deploy verify installed logs start stop status version'
    elif [[ ${COMP_WORDS[2]} == app && $n == 3 ]]; then
        words='deploy start stop restart status version logs check installed remove'
    else
        adapter=$("$cmd" "${COMP_WORDS[1]}" adapter 2>/dev/null) || return 0
        local -a COMP_WORDS=("$adapter" "${COMP_WORDS[@]:2}")
        local COMP_CWORD=$((n-1))
        _robot_sdk_complete
        return 0
    fi
    for item in $words; do
        if [[ $item == "$cur"* ]]; then COMPREPLY+=("$item"); fi
    done
}
complete -F _robot_profile_complete robot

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
