<?php

function isAdmin($user_id)
{
    $admins = [
        OWNER_ID,
        8280083249,
        8182242056,
        8966326173,
        8507731793,
        7167723099
    ];

    return in_array($user_id, $admins);
}