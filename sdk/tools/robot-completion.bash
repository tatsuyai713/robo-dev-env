# Bash completion for the robot SDK. Only local, read-only list commands run.
_robot_sdk_complete() {
    local cmd=${COMP_WORDS[0]} robot=${COMP_WORDS[0]##*/} n=$COMP_CWORD
    local cur=${COMP_WORDS[n]-} prev=${COMP_WORDS[n-1]} action=${COMP_WORDS[1]-} op=${COMP_WORDS[2]-}
    local words='' groups='' key kind item
    COMPREPLY=()
    if (( n == 1 )); then
        words='project train sim config io demo select shell topic node --help'
        if [[ $robot == s1 ]]; then words+=' list id info'; fi
    elif [[ ( $action == topic || $action == node ) && $n == 2 ]]; then
        words='list info'
        if [[ $action == topic ]]; then words+=' echo'; fi
    elif [[ $robot == s1 && ( $action == select || $action == info || $action == shell ) && $n == 2 ]]; then
        while read -r key; do
            if [[ -n $key && $key == "$cur"* ]]; then COMPREPLY+=("$key"); fi
        done < <("$cmd" list --ids 2>/dev/null)
    elif [[ $prev == --engine ]]; then
        words='mujoco isaac'
    elif [[ $prev == --io ]]; then
        compopt -o filenames 2>/dev/null || :
        mapfile -t COMPREPLY < <(compgen -f -- "$cur")
        return 0
    elif [[ $prev == --from ]]; then
        groups=training
    elif [[ $action == config ]]; then
        case $n in
            2) words='get set reset' ;;
            3) words='sim.engine sim.live train.engine train.seed'
               if [[ $robot == s1 ]]; then words+=' train.physics_generations'; else words+=' sim.backend'; fi ;;
            4) if [[ $op == set ]]; then
                   case $prev in
                       *.engine) words='mujoco isaac' ;;
                       sim.live) words='true false' ;;
                       sim.backend) words='robotd mujoco' ;;
                   esac
               fi ;;
        esac
    elif [[ $action == project ]]; then
        if (( n == 2 )); then
            words='new list info build'
            if [[ $robot == s1 ]]; then words+=' deploy run stop export'; fi
            if [[ $robot == duck ]]; then words+=' deploy check run stop'; fi
        elif (( n == 3 )); then
            case $op in
                info) groups=all ;;
                list) words='--app --training' ;;
                build|deploy|run|check|stop) groups=app ;;
                export) groups=training ;;
            esac
        elif [[ $robot == duck && $op != new ]]; then
            if [[ $op == build && $n == 4 ]]; then words='--sim --yocto'; fi
        else
            case $op in
                new) words='--training'
                     if [[ $robot == s1 ]]; then
                         words+=' --from'
                         if [[ " ${COMP_WORDS[*]} " == *' --from '* ]]; then
                             words=''
                             if [[ " ${COMP_WORDS[*]} " != *' --training '* ]]; then words='--io'; fi
                         fi
                     fi ;;
                build|deploy) words='--sim' ;;
                run) words='--sim'
                     if [[ " ${COMP_WORDS[*]} " == *' --sim '* ]]; then words='--live --no-live --engine --x --y'; fi ;;
                export) if (( n > 4 )); then words='--io'; fi ;;
            esac
        fi
    elif [[ $action == train || $action == sim ]]; then
        if (( n == 2 )); then
            groups=training
            if [[ $action == sim ]]; then groups=sim; fi
        elif [[ $action == train ]]; then
            words='--engine --seed'
            if [[ $robot == s1 ]]; then words+=' --physics-generations'; else words+=' --io'; fi
        else
            words='--engine --live --no-live'
        fi
    fi
    if [[ -n $groups ]]; then
        while read -r key kind; do
            [[ $key == "$cur"* ]] || continue
            case $groups in
                app) [[ $kind == app || $kind == inference ]] || continue ;;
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
