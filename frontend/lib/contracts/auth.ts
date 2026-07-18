import type { IsoDateTime } from "@/lib/contracts/common";

export type UserRole = "patient" | "agent" | "moderator" | "review_agent" | "admin";
export type UserStatus = "active" | "disabled";

export interface PublicUser {
  id: string;
  email: string;
  display_name: string;
  role: UserRole;
  status: UserStatus;
  created_at: IsoDateTime;
}

export interface LoginResult {
  access_token: string;
  token_type: "bearer";
  expires_in: number;
  user: PublicUser;
}

export interface UserListResponse {
  items: PublicUser[];
}

export interface UserResponse {
  user: PublicUser;
}
