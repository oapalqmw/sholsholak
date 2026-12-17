<?php

// Edit 63: root main owner = OWNER_ID (Rudi). Added main
// owners (main_owners table) are IDENTICAL everywhere —
// every isMainOwner gate, mini-app section and setting —
// except they can never add another main owner; that one
// action checks isRootMainOwner server-side.
function isRootMainOwner($user_id)
{
    return (int)$user_id === (int)OWNER_ID;
}

function isMainOwner($user_id)
{
    $user_id = (int)$user_id;
    if ($user_id === (int)OWNER_ID) {
        return true;
    }
    global $db;
    if (isset($db)) {
        try {
            $stmt = $db->prepare("SELECT 1 FROM main_owners WHERE user_id = ? LIMIT 1");
            $stmt->execute([$user_id]);
            if ($stmt->fetchColumn()) {
                return true;
            }
        } catch (Exception $e) {
        }
    }
    return false;
}

function isOwner($user_id)
{
    $user_id = (int)$user_id;

    // Edit 63: added main owners pass every owner gate too.
    if (isMainOwner($user_id)) {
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
