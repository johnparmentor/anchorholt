# SPDX-License-Identifier: Apache-2.0
FROM scratch
ARG REVISION
ENV REVISION=$REVISION
COPY service /service
USER 65532:65532
ENTRYPOINT ["/service"]
