import Link from "next/link";
import { ArrowRight, ShieldCheck } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";

export default function HomePage() {
  return (
    <main className="min-h-screen bg-mist px-6 py-16 text-ink">
      <section className="mx-auto max-w-3xl">
        <div className="flex items-center gap-2 text-sm font-semibold text-teal">
          <ShieldCheck className="h-5 w-5" aria-hidden="true" />
          Private health-assistant foundation
        </div>
        <h1 className="mt-5 text-4xl font-bold tracking-tight sm:text-5xl">
          A safe foundation for grounded health information.
        </h1>
        <p className="mt-5 max-w-2xl text-lg leading-8 text-slate-700">
          Cura will answer from an approved knowledge base, cite its evidence, and hand
          control to a human when that is safer. This first iteration establishes the
          protected application boundary before AI features are introduced.
        </p>
        <div className="mt-8">
          <Button asChild>
            <Link href="/login">
              Open synthetic demo
              <ArrowRight className="ml-2 h-4 w-4" aria-hidden="true" />
            </Link>
          </Button>
        </div>
        <Card className="mt-12 border-safety/20 bg-orange-50">
          <CardContent className="pt-6 text-sm leading-6 text-slate-700">
            This assistant provides general health information from an available knowledge
            base. It does not provide a medical diagnosis and is not a substitute for a
            licensed healthcare professional. For urgent concerns, contact local emergency
            services or a qualified healthcare professional.
          </CardContent>
        </Card>
      </section>
    </main>
  );
}

