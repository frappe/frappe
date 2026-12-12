import type { CommentActivity, EmailActivity } from "./types";

/** Reply fits an email that went out or came in, not one still sending or waiting to go out. */
export function canReply(email: EmailActivity) {
  return !email.pending && email.data.deliveryStatus !== "Scheduled";
}

/** `user`, the session user's id or email address, wrote the saved comment. */
export function isCommentAuthor(comment: CommentActivity, user: string) {
  if (comment.pending || !user) return false;
  return [comment.author?.email, comment.author?.name].includes(user);
}
