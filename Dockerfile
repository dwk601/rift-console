FROM --platform=$BUILDPLATFORM node:24-bookworm-slim AS ui
WORKDIR /src/web
COPY web/package.json web/package-lock.json ./
RUN npm ci --ignore-scripts --no-audit --no-fund
COPY web/ ./
ARG VITE_DEMO_FEATURES=false
RUN --network=none npm run build
RUN node scripts/fetch-assets.mjs --dist
RUN --network=none node -p 'require("node:tls").rootCertificates.join("\n")' > /ca-certificates.crt

FROM --platform=$BUILDPLATFORM golang:1.26-bookworm AS build
WORKDIR /src
ENV GOTOOLCHAIN=local
COPY go.mod go.sum ./
RUN go mod download
COPY cmd/ cmd/
COPY internal/ internal/
ARG TARGETOS TARGETARCH
RUN --network=none CGO_ENABLED=0 GOOS="$TARGETOS" GOARCH="$TARGETARCH" \
    go build -trimpath -buildvcs=false -mod=readonly -ldflags='-s -w' -o /payload/rift-console ./cmd/rift-console
COPY --from=ui /src/web/dist/ /payload/web/dist/
COPY --from=ui /ca-certificates.crt /payload/etc/ssl/certs/ca-certificates.crt

FROM scratch
COPY --from=build /payload/ /
USER 65532:65532
EXPOSE 8080
ENTRYPOINT ["/rift-console", "-dist=/web/dist"]
CMD ["-hosted", "-port=8080"]
