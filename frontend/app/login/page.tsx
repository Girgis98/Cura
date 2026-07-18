import { LoginForm } from "@/components/login-form";
import { ThemeToggle } from "@/components/theme-toggle";

export default function LoginPage() {
  return (
    <main className="relative flex min-h-screen items-center justify-center overflow-hidden px-6 py-16">
      <div
        className="pointer-events-none absolute inset-0 bg-[radial-gradient(ellipse_at_30%_20%,_rgba(13,115,119,0.2),_transparent_50%),radial-gradient(ellipse_at_90%_80%,_rgba(12,36,56,0.08),_transparent_45%)] dark:bg-[radial-gradient(ellipse_at_30%_20%,_rgba(45,168,172,0.18),_transparent_50%),radial-gradient(ellipse_at_90%_80%,_rgba(0,0,0,0.35),_transparent_45%)]"
        aria-hidden="true"
      />
      <div className="absolute right-6 top-6 z-10">
        <ThemeToggle />
      </div>
      <div className="relative w-full max-w-md">
        <LoginForm />
      </div>
    </main>
  );
}
