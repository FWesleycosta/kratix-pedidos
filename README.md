# kratix-pedidos

Os pedidos que os times fazem à plataforma do homelab: serviços, bancos,
buckets, namespaces e repositórios. Cada pedido é um arquivo YAML em
`pedidos/pedidos/`, e o arquivo é a fonte do que existe no cluster. Criar o
arquivo cria o recurso, mudar o arquivo muda o recurso e apagar o arquivo apaga
o recurso. A exceção é o repositório: o pedido só o cria, e depois ele é do
time.

> [!WARNING]
> Este repositório é público. Não ponha senha, token ou dado sensível num
> pedido. Isso vale para o nome, o título e a descrição de um repositório
> privado, que ficam à vista aqui.

## O que se pede aqui

| Arquivo | Tipo do pedido (`kind`) | O que a plataforma cria |
|---|---|---|
| `servico-<nome>.yaml` | `Servico` | uma API no ar em `https://<nome>.apps.lab.local` |
| `<serviço>-<banco>.yaml` | `postgresql` | um banco PostgreSQL no cluster, para esse serviço |
| `bucket-<time>-<nome>.yaml` | `Bucket` | um bucket na AWS |
| `team-<time>.yaml` | `TeamNamespace` | um namespace para o time, com limite de recursos |
| `repositorio-<nome>.yaml` | `Repositorio` | um repositório no GitHub, com os arquivos padrão e as branches `main` e `develop` |

O caminho normal é pedir pelo portal (Backstage), na tela Criar: ele monta o
arquivo e abre o PR. Dá para escrever o arquivo à mão, e as regras são as
mesmas.

## Como um pedido anda

1. O portal (ou uma pessoa) abre um PR para a `main` com o arquivo do pedido.
2. Dois checks precisam passar: **Catálogo no padrão**, que confere se o time e
   o sistema do pedido existem no catálogo do portal, e **Recursos em uso têm
   pedido**, que confere o formato do pedido, quem pede e o uso de bancos e
   buckets. A `main` só muda por PR. Quem é do time dono ou da plataforma não
   precisa de aprovação: abre o PR e faz o merge, pelo GitHub ou pelo portal.
3. Depois do merge, o Argo CD (a ferramenta que aplica no cluster o que está
   no Git) aplica o arquivo no namespace `pedidos`.
4. O Kratix (o orquestrador da plataforma) recebe o pedido, gera os arquivos
   que o atendem e os grava no repositório `homelab-kratix-state`, de onde o
   Argo CD os aplica.
5. O estado aparece no próprio pedido e na tela Meus pedidos do portal.

Os detalhes de cada passo estão no
[README do Kratix](https://github.com/FWesleycosta/homelab-gitops/blob/develop/plataforma/kratix/README.md),
no homelab-gitops.

## Regras

- Todo pedido usa `namespace: pedidos`. O Argo CD recusa outro namespace e
  qualquer tipo fora da tabela acima.
- Os campos e os limites de cada pedido estão no contrato da Promise (a
  definição do serviço oferecido), em
  [`kratix/promises/`](https://github.com/FWesleycosta/homelab-gitops/tree/develop/plataforma/kratix/promises)
  do homelab-gitops. Cada pasta tem um pedido completo em
  `examples/request.yaml`. O cluster recusa um pedido fora do contrato.
- Só o que está em `pedidos/` vai para o cluster. Este README fica de fora.
- Cada pedido fica no próprio arquivo, em `pedidos/pedidos/`, com o nome da
  tabela acima. O check recusa outra pasta, outro nome e outra extensão.

## Quem pode mexer num pedido

- **Criar, mudar ou apagar:** o time dono ou a plataforma. Até um comentário no
  arquivo conta como mudança. Se o pedido troca de time, vale para o time de
  antes e para o de depois.
- **Mudar com quem um bucket é compartilhado (`compartilhadoCom`):** só o time
  dono.
- **`trilha.io/solicitante`:** num pedido novo, ou quando muda, é quem abriu ou
  quem aprovou o PR.

Os times são os do catálogo do portal, e o nome do `User` no catálogo precisa
ser o login da pessoa no GitHub. Quem não é do time pode abrir o PR, e a
aprovação de alguém do time libera o check:

- A branch do PR precisa ser deste repositório. O check sempre falha em PR de
  fork.
- A aprovação vale só para o último commit. Depois de um commit novo, inclusive
  o do botão **Update branch**, aprove de novo.
- Quem abriu o PR só conta se o último push foi dele. Se outra pessoa enviou um
  commit, é preciso uma aprovação.
- O check se repete sozinho depois de cada aprovação, dada ou retirada. Antes do
  merge, veja em **Actions** se a última execução de **Repetir o check de uso**
  terminou bem. Se ela falhou, o check ainda mostra o resultado anterior: envie
  um commit novo ao PR e peça a aprovação de novo. Isso acontece, por exemplo,
  30 dias depois da primeira execução ou depois de 50 repetições, que são os
  limites do GitHub.

## Mudar os checks

Os checks dos pedidos rodam os scripts da `main`, e não os do PR. Isso vale só
para `.github/scripts/`: confira à mão, antes do merge, toda mudança em
`.github/`.

- **Script:** o check **Testes dos scripts** roda os testes no PR, mas não é
  obrigatório. Espere que ele passe antes do merge.
- **Argumento novo:** faça dois PRs. No primeiro, o script passa a aceitar o
  argumento, ainda opcional. No segundo, o workflow passa a usá-lo. Num PR só, o
  check falha, porque o script da `main` ainda não conhece o argumento.
- **Script quebrado na `main`:** todos os PRs falham, até o da correção. O dono
  do repositório desativa a regra `exige-catalogo` (Settings → Rules →
  Rulesets), faz o merge da correção e ativa a regra de novo.

## Antes de apagar um pedido

- **Serviço:** o namespace dele sai junto, com tudo o que está dentro,
  inclusive o banco. Por isso, o check **Recursos em uso têm pedido** falha
  no PR que apaga um serviço com banco: apague antes o banco, num PR só dele.
  Prefira **Desligar serviço** no portal, que também
  arquiva o repositório do código. Se o serviço usa banco ou bucket, siga a
  ordem de
  [Desligar um serviço](https://github.com/FWesleycosta/homelab-gitops/blob/develop/plataforma/kratix/README.md#desligar-um-serviço).
- **Banco:** os dados são apagados. Se um serviço usa o banco, tire-o antes da
  lista `usa` do pedido do serviço.
- **Bucket:** a AWS só apaga o bucket vazio. Com arquivos dentro, a exclusão
  fica presa até alguém esvaziar o bucket.
- **Repositório:** apagar o pedido não apaga o repositório. Para acabar com ele,
  apague-o no GitHub e depois apague o pedido.

<!-- Linha de teste: não mesclar. -->
