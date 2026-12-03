<?php

function isMainOwner($user_id)
{
    return (int)$user_id === (int)OWNER_ID;
}

function isOwner($user_id)
{
    $user_id = (int)$user_id;

    if ($user_id === (int)OWNER_ID) {
        return true;
    }

    // Extra owners stored in the database (added with .تنظیم مالک).
    global $db;
    if (isset($db)) {
        try {
            $stmt = $db->prepare("SELECT 1 FROM owners WHERE user_id = ? LIMIT 1");
            $stmt->execute([$user_id]);
            if ($stmt->fetchColumn()) {
                return true;
            }
        } catch (Exception $e) {
            // Table does not exist yet (database created before the migration).
        }
    }

    return false;
}

function getStaticAdminIds()
{
    return [
        OWNER_ID,
        8280083249,
        8182242056,
        8966326173,
        8507731793,
        7167723099
    ];
}

function isAdmin($user_id)
{
    $user_id = (int)$user_id;

    // Owners (main + extra) are admins too.
    if (isOwner($user_id)) {
        return true;
    }

    $admins = getStaticAdminIds();

    if (in_array($user_id, $admins)) {
        return true;
    }

    // Dynamic admins stored in the database (added with .تنظیم مدیر).
    global $db;
    if (isset($db)) {
        try {
            $stmt = $db->prepare("SELECT 1 FROM admins WHERE user_id = ? LIMIT 1");
            $stmt->execute([$user_id]);
            if ($stmt->fetchColumn()) {
                return true;
            }
        } catch (Exception $e) {
            // Table does not exist yet (database created before the migration).
        }
    }

    return false;
}
