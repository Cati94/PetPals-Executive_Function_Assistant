"""
Decompositor de tarefas do PetPals.

Transforma uma tarefa grande numa sequência de micro-passos concretos.
Suporta templates locais por contexto/palavras-chave e integração
opcional com Ollama local.
"""

from __future__ import annotations

import requests

from app.core.config import settings
from app.core.logger import logger


CONTEXT_TEMPLATES: dict[str, list[str]] = {
    "study": [
        "Abrir o material ou apontamentos num só separador",
        "Ler apenas o primeiro tópico ou parágrafo durante 5 minutos",
        "Sublinhar ou anotar 2 ideias principais com as tuas palavras",
        "Fazer 1 exercício curto ou rever o que anotaste",
        "Fechar o material e marcar este bloco como concluído",
    ],
    "programming": [
        "Abrir o projeto e localizar exatamente o ficheiro necessário",
        "Ler a função ou erro atual sem tentar resolver tudo já",
        "Fazer uma alteração pequena e focada",
        "Executar os testes ou confirmar se arranca sem erros",
        "Guardar as alterações e registar o próximo ponto se faltar algo",
    ],
    "health": [
        "Preparar o espaço ou o que precisas por perto (ex.: água)",
        "Fazer apenas os primeiros 2 minutos com calma",
        "Continuar ao teu ritmo sem pressa",
        "Parar um momento para respirar e verificar como te sentes",
    ],
    "personal": [
        "Ir até ao local e escolher apenas uma pequena zona ou item",
        "Reunir o essencial que precisas para começar",
        "Tratar de um bloco curto durante 5 minutos",
        "Arrumar o básico à volta e dar por concluído",
    ],
    "general": [
        "Abrir ou preparar apenas o que é necessário para o primeiro minuto",
        "Definir o mínimo aceitável para este passo ficar feito",
        "Executar a parte principal em blocos curtos",
        "Fazer uma verificação rápida do resultado",
        "Fechar e assinalar a tarefa como concluída",
    ],
}


class TaskDecomposer:
    """Divide tarefas em passos pequenos e acionáveis."""

    def decompose(self, task, use_ollama: bool = False) -> list[str]:
        """Decompõe uma tarefa em passos, com Ollama opcional e fallback local."""
        if use_ollama:
            ai_steps = self.decompose_with_ollama(task)
            if ai_steps:
                return ai_steps

        return self.decompose_local(task)

    def decompose_local(self, task) -> list[str]:
        """Decompõe usando regras locais previsíveis por título e contexto."""
        title = (getattr(task, "title", "") or "").lower()
        context = (getattr(task, "context", "general") or "general").lower()

        if "readme" in title:
            return [
                "Abrir o projeto no editor ou terminal",
                "Abrir o ficheiro README.md",
                "Rever a secção que precisa de atualização",
                "Escrever ou ajustar o texto essencial",
                "Guardar o ficheiro e confirmar a leitura",
            ]

        if "bugs" in title or "bug" in title or "erro" in title:
            return [
                "Abrir o projeto",
                "Reproduzir o erro uma vez para confirmar o sintoma",
                "Localizar a linha ou módulo onde o erro acontece",
                "Aplicar uma correção pequena",
                "Correr os testes para confirmar que ficou resolvido",
            ]

        if "estudar" in title or "aprender" in title or "ler" in title:
            return list(CONTEXT_TEMPLATES["study"])

        if "petpals" in title:
            return [
                "Abrir o projeto PetPals",
                "Confirmar o ponto exato onde ficaste",
                "Escolher uma melhoria pequena e isolada",
                "Implementar e testar essa melhoria",
            ]

        if any(word in title for word in ("limpar", "arrumar", "organizar", "casa", "quarto")):
            return [
                "Escolher apenas uma superfície pequena (ex.: secretária ou mesa)",
                "Retirar lixo ou objetos fora do sítio em 3 minutos",
                "Agrupar o que fica no mesmo lugar",
                "Parar quando essa zona estiver livre e respirar fundo",
            ]

        if any(word in title for word in ("email", "responder", "mensagem", "ligar")):
            return [
                "Abrir apenas a mensagem ou contacto específico",
                "Escrever um rascunho curto sem procurar perfeição",
                "Rever rapidamente se falta alguma data ou anexo",
                "Enviar e fechar a janela da conversa",
            ]

        if any(word in title for word in ("compras", "mercado", "supermercado")):
            return [
                "Verificar rapidamente o que falta em casa",
                "Apontar 3 a 5 itens essenciais numa lista",
                "Pegar no saco reutilizável e chaves",
                "Comprar o essencial da lista e guardar ao chegar",
            ]

        if context in CONTEXT_TEMPLATES:
            return list(CONTEXT_TEMPLATES[context])

        return [
            f"Preparar o essencial para: {task.title}",
            "Fazer apenas os primeiros 2 minutos sem pressão",
            "Avançar um bloco curto até um ponto estável",
            "Rever o essencial e dar por concluído",
        ]

    def decompose_with_ollama(self, task, timeout: float = 8.0) -> list[str] | None:
        """Tenta gerar 4 a 6 micro-passos concretos usando o Ollama local."""
        title = getattr(task, "title", "")
        description = getattr(task, "description", "") or "Sem descrição"
        context = getattr(task, "context", "general") or "general"

        prompt = (
            "És um assistente calmo para pessoas neurodivergentes (TDAH e autismo). "
            "Divide a tarefa abaixo em 4 a 6 micro-passos muito concretos, curtos e "
            "fáceis de iniciar em português de Portugal. Escreve apenas um passo por linha, "
            "sem numeração, sem marcadores e sem explicações.\n\n"
            f"Tarefa: {title}\n"
            f"Descrição: {description}\n"
            f"Contexto: {context}"
        )

        try:
            response = requests.post(
                f"{settings.OLLAMA_HOST.rstrip('/')}/api/generate",
                json={
                    "model": settings.OLLAMA_MODEL,
                    "prompt": prompt,
                    "stream": False,
                },
                timeout=timeout,
            )
            response.raise_for_status()
            raw_text = response.json().get("response", "")
        except Exception as exc:
            logger.info(f"Ollama indisponível, a usar templates locais: {exc}")
            return None

        return self.parse_steps_text(raw_text) or None

    @staticmethod
    def parse_steps_text(raw_text: str) -> list[str]:
        """Extrai passos limpos de texto em várias linhas (manual ou IA)."""
        steps: list[str] = []
        for line in raw_text.splitlines():
            cleaned = line.strip()
            if not cleaned:
                continue
            # Remover prefixos comuns como "1.", "1)", "-", "*"
            cleaned = cleaned.lstrip("-*• ").strip()
            if len(cleaned) > 2 and cleaned[0].isdigit() and cleaned[1] in (".", ")"):
                cleaned = cleaned[2:].strip()
            if cleaned:
                steps.append(cleaned[:200])
        return steps
