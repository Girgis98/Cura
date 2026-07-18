import Link from "next/link";
import { Activity, ArrowRight, ShieldCheck } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";

export default function HomePage() {
  return (
    <main className="min-h-screen bg-mist px-6 py-16 text-ink">
      <section className="mx-auto max-w-3xl">
        <div className="flex items-center gap-3">
          <Activity className="h-10 w-10 text-teal sm:h-12 sm:w-12" aria-hidden="true" />
          <p className="text-4xl font-bold tracking-tight text-ink sm:text-5xl">Cura</p>
        </div>
        <h1 className="mt-6 max-w-2xl text-2xl font-semibold tracking-tight text-slate-800 sm:text-3xl">
          Grounded health information, with a clear path to a human when needed.
        </h1>
        <p className="mt-4 max-w-2xl text-base leading-7 text-slate-700 sm:text-lg sm:leading-8">
          Answers come from an approved knowledge base with citations. Control hands off to a
          representative when that is safer.
        </p>
        <div className="mt-8">
          <Button asChild>
            <Link href="/login">
              Open synthetic demo
              <ArrowRight className="ml-2 h-4 w-4" aria-hidden="true" />
            </Link>
          </Button>
        </div>
        <Card className="mt-14 border-safety/20 bg-orange-50">
          <CardContent className="flex gap-3 pt-6 text-sm leading-6 text-slate-700">
            <ShieldCheck className="mt-0.5 h-5 w-5 shrink-0 text-safety" aria-hidden="true" />
            <p>
              This assistant provides general health information from an available knowledge base. It
              does not provide a medical diagnosis and is not a substitute for a licensed healthcare
              professional. For urgent concerns, contact local emergency services or a qualified
              healthcare professional.
            </p>
          </CardContent>
        </Card>
      </section>
    </main>
  );
}
