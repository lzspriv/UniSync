/* --- ⚙️ Supabase 初始化 --- */
const SUPABASE_URL = "https://enodcxbwqqigqfwnjlwc.supabase.co";
const SUPABASE_KEY = "sb_publishable_4oUBmjde-G-YsVS9bTo0bA_iA8kvSEv";
const _supabase = supabase.createClient(SUPABASE_URL, SUPABASE_KEY);

/* --- 🖥️ UI 元件選取 --- */
const authElements = {
    loginBtn: document.getElementById('login-btn'),
    logoutBtn: document.getElementById('logout-btn'),
    userInfo: document.getElementById('user-info'),
    userName: document.getElementById('user-name'),
    userAvatar: document.getElementById('user-avatar'),
    discordInput: document.getElementById('discord-input'),
    telegramBotTokenInput: document.getElementById('telegram-bot-token-input'),
    telegramChatIdInput: document.getElementById('telegram-chat-id-input'),
    saveProfileBtn: document.getElementById('save-profile-btn'),
    updateSubBtn: document.getElementById('update-sub-btn'),
    monitoringStatus: document.getElementById('monitoring-status')
};

function setDashboardMetric(elementId, value) {
    const el = document.getElementById(elementId);
    if (el) el.textContent = value;
}

/* --- 🔑 認證邏輯 --- */

// Google 登入
async function loginWithGoogle() {
    const redirectTo = window.location.origin + window.location.pathname;
    await _supabase.auth.signInWithOAuth({
        provider: 'google',
        options: { redirectTo }
    });
}

// 登出
async function logout() {
    await _supabase.auth.signOut();
    // 重置訂閱計數
    setDashboardMetric('active-subscriptions-count', '--');
    setDashboardMetric('global-keyword-matches-count', '--');
    setDashboardMetric('global-keywords-count', '--');
    window.location.reload();
}

// 更新監控武是連線狀態
function updateMonitoringStatus(isConnected) {
    if (!authElements.monitoringStatus) return;
    if (isConnected) {
        authElements.monitoringStatus.className = 'flex items-center gap-1.5 text-sm font-bold text-green-600 bg-green-50 px-2 py-1 rounded-md';
        authElements.monitoringStatus.innerHTML = '<span class="w-2 h-2 bg-green-500 rounded-full status-pulse"></span> 全校網頁監控中';
    } else {
        authElements.monitoringStatus.className = 'flex items-center gap-1.5 text-sm font-bold text-slate-400 bg-slate-100 px-2 py-1 rounded-md';
        authElements.monitoringStatus.innerHTML = '<span class="w-2 h-2 bg-slate-400 rounded-full"></span> 未連線';
    }
}

// 更新登入狀態 UI
function updateAuthUI(user) {
    if (user) {
        authElements.loginBtn.classList.add('hidden');
        authElements.userInfo.classList.remove('hidden');
        authElements.userName.innerText = user.user_metadata.full_name || user.email;
        authElements.userAvatar.src = user.user_metadata.avatar_url || "";
        updateMonitoringStatus(true);
    } else {
        authElements.loginBtn.classList.remove('hidden');
        authElements.userInfo.classList.add('hidden');
        authElements.discordInput.value = "";
        authElements.telegramBotTokenInput.value = "";
        authElements.telegramChatIdInput.value = "";
        updateMonitoringStatus(false);
        setDashboardMetric('active-subscriptions-count', '--');
        setDashboardMetric('global-keyword-matches-count', '--');
        setDashboardMetric('global-keywords-count', '--');
        const onlySelected = document.getElementById('menu-selected-only');
        if (onlySelected) onlySelected.checked = false;
        window.applyMenuFilter?.();
    }
}

// 認證及選單設定各自非同步載入，兩者皆就緒後才能儲存。
let subscriptionSession = null;
function restoreSubscriptions() {
    if (!window.applyMenuSelection) return;
    const selected = applyMenuSelection(subscriptionSession?.ids ?? new Set());
    if (subscriptionSession?.ids) {
        setDashboardMetric('active-subscriptions-count', selected.size);
    }
}
window.addEventListener('menu:ready', restoreSubscriptions);

async function syncUserData(state) {
    const { userId } = state;
    // 1. 載入 Webhook 設定
    const { data: profile, error: profileError } = await _supabase
        .from('profiles')
        .select('discord_webhook,telegram_bot_token,telegram_chat_id')
        .eq('id', userId)
        .single();

    if (state !== subscriptionSession) return;
    if (profileError) console.error('載入 profile 時發生錯誤', profileError);
    if (profile) {
        authElements.discordInput.value = profile.discord_webhook || "";
        authElements.telegramBotTokenInput.value = profile.telegram_bot_token || "";
        authElements.telegramChatIdInput.value = profile.telegram_chat_id || "";
    }

    // 2. 載入訂閱偏好
    const { data: subs, error: subsError } = await _supabase
        .from('user_subscriptions')
        .select('category_id')
        .eq('user_id', userId);

    if (state !== subscriptionSession) return;
    if (subsError) {
        console.error('載入 subscriptions 時發生錯誤', subsError);
        return; // 沒辦法同步訂閱就跳出
    }

    state.ids = new Set((subs || []).map(row => row.category_id));
    restoreSubscriptions();
}

/* --- 💾 儲存操作 --- */

// 儲存通知設定[cite: 1]
authElements.saveProfileBtn.addEventListener('click', async () => {
    const { data: { session } } = await _supabase.auth.getSession();
    if (!session) return alert("請先登入！");
    authElements.saveProfileBtn.disabled = true;
    const { data, error } = await _supabase.from('profiles').upsert({
        id: session.user.id,
        discord_webhook: authElements.discordInput.value,
        telegram_bot_token: authElements.telegramBotTokenInput.value,
        telegram_chat_id: authElements.telegramChatIdInput.value,
        updated_at: new Date().toISOString()
    });
    authElements.saveProfileBtn.disabled = false;

    if (error) {
        console.error('儲存 profile 失敗', error);
        return alert("儲存失敗: " + error.message);
    }

    alert("通知設定已儲存 🚀");
});

async function saveSubscriptionChanges(state, available, selected) {
    const { userId } = state;
    const { data, error } = await _supabase.from('user_subscriptions')
        .select('category_id').eq('user_id', userId);
    if (error) throw error;
    if (state !== subscriptionSession) return;

    const existing = new Set(data.map(row => row.category_id));
    const additions = [...selected].filter(id => !existing.has(id));
    const removals = [...existing].filter(id => available.has(id) && !selected.has(id));

    // 先新增再移除，只改動當前選單中的分類。失敗時再按一次可接續未完成的差異。
    if (additions.length) {
        const { error } = await _supabase.from('user_subscriptions')
            .insert(additions.map(category_id => ({ user_id: userId, category_id })));
        if (error) throw error;
    }
    for (let i = 0; i < removals.length; i += 50) {
        if (state !== subscriptionSession) return;
        const { error } = await _supabase.from('user_subscriptions')
            .delete().eq('user_id', userId).in('category_id', removals.slice(i, i + 50));
        if (error) throw error;
    }
}

authElements.updateSubBtn.addEventListener('click', async () => {
    const state = subscriptionSession;
    if (!state) return alert('請先登入！');
    const available = window.menuCategoryIds?.();
    if (!state.ids || !available?.size) return alert('訂閱資料尚未載入，請稍後再試或重新整理。');

    const selected = menuCategoryIds(true);
    const button = authElements.updateSubBtn;
    const prevText = button.innerText;
    button.disabled = true;
    button.innerText = '同步中...';
    try {
        await saveSubscriptionChanges(state, available, selected);
        if (state !== subscriptionSession) return;
        state.ids = selected;
        setDashboardMetric('active-subscriptions-count', selected.size);
        window.dispatchEvent(new CustomEvent('subscriptions:updated', {
            detail: { userId: state.userId, categoryIds: [...selected] }
        }));
        alert('訂閱偏好已更新 🔔');
    } catch (error) {
        if (state !== subscriptionSession) return;
        console.error('同步訂閱失敗', error);
        setDashboardMetric('active-subscriptions-count', '--');
        alert('訂閱可能尚未全部同步，請再次更新訂閱偏好。');
    } finally {
        button.disabled = false;
        button.innerText = prevText;
    }
});

/* --- 🚀 初始化與事件綁定 --- */
authElements.loginBtn.addEventListener('click', loginWithGoogle);
authElements.logoutBtn.addEventListener('click', logout);

_supabase.auth.onAuthStateChange((_event, session) => {
    const user = session?.user;
    if (user && subscriptionSession?.userId === user.id) return;
    updateAuthUI(null);
    subscriptionSession = user ? { userId: user.id, ids: null } : null;
    restoreSubscriptions();
    if (user) {
        updateAuthUI(user);
        syncUserData(subscriptionSession);
    }
});
