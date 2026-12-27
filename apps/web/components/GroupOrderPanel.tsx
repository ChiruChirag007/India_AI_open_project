"use client";

import { useEffect, useRef, useState } from "react";
import { apiJson, rupees, type GroupOrder, type Preview } from "../lib/api";

type Props = {
  token: string;
  profileReady: boolean;
  group: GroupOrder | null;
  onGroupChange: (group: GroupOrder | null) => void;
  onRequireAccount: () => void;
};

export default function GroupOrderPanel({
  token, profileReady, group, onGroupChange, onRequireAccount,
}: Props) {
  const [shareUrl, setShareUrl] = useState("");
  const [preview, setPreview] = useState<Preview | null>(null);
  const [highTotalStage, setHighTotalStage] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [pendingInvite, setPendingInvite] = useState("");
  const processingInvite = useRef("");
  const promptedForAccount = useRef(false);

  useEffect(() => {
    const url = new URL(window.location.href);
    const invite = url.searchParams.get("group");
    const savedInvite = sessionStorage.getItem("twiggy_pending_group_invite");
    if (invite) {
      sessionStorage.setItem("twiggy_pending_group_invite", invite);
      url.searchParams.delete("group");
      window.history.replaceState(window.history.state, "", `${url.pathname}${url.search}${url.hash}`);
    }
    setPendingInvite(invite || savedInvite || "");
  }, []);

  async function refreshGroup(groupId: string) {
    if (!token) return;
    const saved = await apiJson<GroupOrder>(`/api/group-orders/${encodeURIComponent(groupId)}`, token);
    onGroupChange(saved);
    const savedShareLink = sessionStorage.getItem("twiggy_group_share_link");
    setShareUrl(saved.is_host && savedShareLink ? savedShareLink : "");
  }

  useEffect(() => {
    if (!token || !profileReady || pendingInvite) return;
    const savedId = sessionStorage.getItem("twiggy_group_id");
    if (savedId && savedId !== group?.id) {
      refreshGroup(savedId).catch(error => {
        sessionStorage.removeItem("twiggy_group_id");
        onGroupChange(null);
        setError(error instanceof Error ? error.message : "Could not load the group order.");
      });
    }
  }, [token, profileReady, pendingInvite, group?.id]);

  useEffect(() => {
    if (!pendingInvite) return;
    if (!token) {
      if (!promptedForAccount.current) {
        promptedForAccount.current = true;
        onRequireAccount();
      }
      return;
    }
    if (!profileReady || processingInvite.current === pendingInvite) return;
    processingInvite.current = pendingInvite;
    setBusy(true);
    setError("");
    apiJson<GroupOrder>("/api/group-orders/join", token, {
      method: "POST", body: JSON.stringify({ invite_token: pendingInvite }),
    }).then(joined => {
      sessionStorage.removeItem("twiggy_pending_group_invite");
      sessionStorage.setItem("twiggy_group_id", joined.id);
      sessionStorage.removeItem("twiggy_group_share_link");
      setPendingInvite("");
      setPreview(null);
      setHighTotalStage(false);
      onGroupChange(joined);
      setNotice(`Joined ${joined.host}'s group order.`);
    }).catch(error => {
      processingInvite.current = "";
      setError(error instanceof Error ? error.message : "Could not join this group order.");
    }).finally(() => setBusy(false));
  }, [pendingInvite, token, profileReady, onGroupChange, onRequireAccount]);

  useEffect(() => {
    if (!group || !token || group.status !== "OPEN") return;
    const timer = window.setInterval(() => {
      refreshGroup(group.id).catch(error => {
        setError(error instanceof Error ? error.message : "Could not refresh the group cart.");
      });
    }, 5000);
    return () => window.clearInterval(timer);
  }, [group?.id, group?.status, token]);

  useEffect(() => {
    if (group && preview && group.version !== preview.version) {
      setPreview(null);
      setHighTotalStage(false);
    }
  }, [group?.version, preview?.version]);

  async function createGroup() {
    if (!token || !profileReady) {
      onRequireAccount();
      return;
    }
    setBusy(true); setError(""); setNotice(""); setPreview(null);
    try {
      const created = await apiJson<GroupOrder & { invite_token: string }>("/api/group-orders", token, {
        method: "POST",
      });
      const url = new URL(window.location.href);
      url.search = "";
      url.hash = "";
      url.searchParams.set("group", created.invite_token);
      const link = url.toString();
      sessionStorage.setItem("twiggy_group_id", created.id);
      sessionStorage.setItem("twiggy_group_share_link", link);
      setShareUrl(link);
      onGroupChange(created);
      setNotice("Group order created. Share the link with friends; it expires in two hours.");
    } catch (error) {
      setError(error instanceof Error ? error.message : "Could not create a group order.");
    } finally { setBusy(false); }
  }

  async function updateQuantity(dishId: string, quantity: number) {
    if (!group || !token) return;
    setBusy(true); setError("");
    try {
      const updated = await apiJson<GroupOrder>(
        `/api/group-orders/${encodeURIComponent(group.id)}/items/${encodeURIComponent(dishId)}`,
        token, { method: "PATCH", body: JSON.stringify({ quantity }) },
      );
      onGroupChange(updated);
      setPreview(null); setHighTotalStage(false);
    } catch (error) {
      setError(error instanceof Error ? error.message : "Could not update your group item.");
    } finally { setBusy(false); }
  }

  async function createPreview() {
    if (!group || !token) return;
    setBusy(true); setError(""); setNotice("");
    try {
      const next = await apiJson<Preview>(`/api/group-orders/${encodeURIComponent(group.id)}/preview`, token, {
        method: "POST",
      });
      setPreview(next);
      setHighTotalStage(false);
      await refreshGroup(group.id);
    } catch (error) {
      setError(error instanceof Error ? error.message : "Could not preview the group order.");
    } finally { setBusy(false); }
  }

  async function placeOrder() {
    if (!group || !preview || !token) return;
    if (preview.total_paise > 200000 && !highTotalStage) {
      setHighTotalStage(true);
      return;
    }
    setBusy(true); setError(""); setNotice("");
    try {
      const result = await apiJson<{ id: string }>(
        `/api/group-orders/${encodeURIComponent(group.id)}/place`, token, {
          method: "POST",
          body: JSON.stringify({
            confirmation_id: preview.confirmation_id,
            confirmed: true,
            high_total_reconfirmed: preview.total_paise > 200000 && highTotalStage,
          }),
        },
      );
      setPreview(null); setHighTotalStage(false);
      setNotice(`Group order placed. Order ID ${result.id}`);
      await refreshGroup(group.id);
    } catch (error) {
      setError(error instanceof Error ? error.message : "Could not place the group order.");
      setPreview(null); setHighTotalStage(false);
    } finally { setBusy(false); }
  }

  async function copyLink() {
    if (!shareUrl) return;
    try {
      await navigator.clipboard.writeText(shareUrl);
      setNotice("Invite link copied.");
    } catch (error) {
      setError(error instanceof Error ? error.message : "Could not copy the invite link.");
    }
  }

  return (
    <section className="panel group-order-panel" aria-label="Group order">
      <div className="panel-heading">
        <div className="heading-icon blue">+</div>
        <div><h2>Group order</h2><p>Share one restaurant cart with friends</p></div>
      </div>
      {error && <div className="notice" role="alert">{error}</div>}
      {notice && <div className="notice" role="status">{notice}</div>}
      {!group ? <>
        <p>Start a shared order or open a friend's invite link. Everyone needs an account and profile.</p>
        <button className="primary-button" disabled={busy || !token || !profileReady} onClick={createGroup}>
          {busy ? "Working…" : "Create group order"}
        </button>
        {!token && <button className="auth-switch" onClick={onRequireAccount}>Sign in or create an account</button>}
        {token && !profileReady && <p>Finish setting up your profile to create or join a group.</p>}
      </> : <>
        <div className="group-summary">
          <strong>{group.is_host ? "You are hosting" : `Hosted by ${group.host}`}</strong>
          <span>{group.restaurant?.name || "Choose a restaurant by adding a dish"}</span>
          <span>{group.members.length} member{group.members.length === 1 ? "" : "s"} ·
            {" "}{group.status === "OPEN" ? `Expires ${new Date(group.expires_at).toLocaleTimeString()}` : group.status.toLowerCase()}</span>
        </div>
        {group.is_host && group.status === "OPEN" && shareUrl && <div className="group-share">
          <label htmlFor="group-share-link">Invite link</label>
          <input id="group-share-link" readOnly value={shareUrl}/>
          <button type="button" className="auth-switch" onClick={copyLink}>Copy invite link</button>
        </div>}
        <ul className="group-member-list">
          {group.members.map((member, index) => <li key={`${member.display_name}-${index}`}>
            {member.display_name}{member.is_host ? " (host)" : ""}
          </li>)}
        </ul>
        {group.items.length === 0 ? <p>No items yet. Ask Genie to find dishes, then choose “Add to group”.</p> :
          <div className="group-items">
            {group.items.map((item, index) => <div className="group-item" key={`${item.dish_id}-${item.contributor}-${index}`}>
              <div><strong>{item.name}</strong><small>{item.contributor} · {rupees(item.subtotal_paise)}</small></div>
              {item.can_edit && group.status === "OPEN" && <div className="quantity-control">
                <button aria-label={`Remove one ${item.name}`} disabled={busy}
                  onClick={() => updateQuantity(item.dish_id, item.quantity - 1)}>−</button>
                <span>{item.quantity}</span>
                <button aria-label={`Add one ${item.name}`} disabled={busy}
                  onClick={() => updateQuantity(item.dish_id, item.quantity + 1)}>+</button>
              </div>}
            </div>)}
          </div>}
        <div className="cart-total"><span>Group total</span><strong>{rupees(group.total_paise)}</strong></div>
        {group.is_host && group.status === "OPEN" && <>
          {!preview ? <button className="primary-button" disabled={busy || group.items.length === 0}
            onClick={createPreview}>Review group order</button> : <div className="preview-box">
            <div className="preview-title">Group order preview</div>
            <p>{preview.restaurant?.name} · Deliver to the host's address</p>
            <div className="preview-total"><span>Total</span><strong>{rupees(preview.total_paise)}</strong></div>
            {preview.total_paise > 200000 && <p>
              {highTotalStage ? "Confirm again: this group total is above ₹2,000." :
                "A second confirmation is required for totals above ₹2,000."}
            </p>}
            <button className="primary-button" disabled={busy} onClick={placeOrder}>
              {highTotalStage ? "Reconfirm and place group order" : "Confirm group order"}
            </button>
          </div>}
        </>}
        <button className="auth-switch" disabled={busy} onClick={() => {
          sessionStorage.removeItem("twiggy_group_id");
          sessionStorage.removeItem("twiggy_group_share_link");
          setShareUrl(""); setPreview(null); setHighTotalStage(false);
          onGroupChange(null);
        }}>Close group view</button>
      </>}
    </section>
  );
}
